"""House Projects web server: the JSON API plus the phone page. Served through Home Assistant ingress under a
per-install path prefix, so the page only uses relative URLs (fetch("api/state"))."""
import datetime
import ipaddress
import json
import os
import re
from typing import List, Literal, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

import db
import house
import importer

HERE = os.path.dirname(os.path.abspath(__file__))


def _version():
    try:
        with open(os.path.join(HERE, "config.yaml")) as f:
            return re.search(r'^version:\s*"?([^"\n]+)"?', f.read(), re.M).group(1)
    except Exception:
        return "dev"


VERSION = _version()

db.init_db()
app = FastAPI(title="House Projects", docs_url=None, redoc_url=None, openapi_url=None)

# Only Home Assistant's ingress proxy (172.30.32.2, already logged in to HA) may talk to the add-on.
INGRESS = ipaddress.ip_address("172.30.32.2")
MAX_BODY = 200_000
MAX_IMPORT = 5_000_000


@app.middleware("http")
async def only_home_assistant(request: Request, call_next):
    if os.getenv("SUPERVISOR_TOKEN"):
        try:
            ok = ipaddress.ip_address(request.client.host) == INGRESS
        except Exception:
            ok = False
        if not ok:
            return JSONResponse({"detail": "Open House Projects from Home Assistant."}, status_code=403)
    limit = MAX_IMPORT if request.url.path.startswith("/api/import") else MAX_BODY
    if int(request.headers.get("content-length") or 0) > limit:
        return JSONResponse({"detail": "That is too much at once."}, status_code=413)
    return await call_next(request)


class NoCacheStatic(StaticFiles):
    """ETag revalidation (a cheap 304) so phones pick up new JS right after an add-on update."""
    async def get_response(self, path, scope):
        r = await super().get_response(path, scope)
        r.headers["Cache-Control"] = "no-cache"
        return r


app.mount("/static", NoCacheStatic(directory=os.path.join(HERE, "static")), name="static")


@app.get("/", response_class=HTMLResponse)
def index():
    with open(os.path.join(HERE, "static", "index.html"), encoding="utf-8") as f:
        return HTMLResponse(f.read().replace("__V__", VERSION), headers={"Cache-Control": "no-cache"})


@app.exception_handler(house.NotFound)
def _not_found(_request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=404)


@app.exception_handler(house.Invalid)
def _invalid(_request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=409)


# ── Validation helpers ─────────────────────────────────────────────────────────────────────────────────────────────

def _clean(v, limit):
    if v is None:
        return None
    v = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(v)).strip()
    if len(v) > limit:
        raise ValueError(f"keep it under {limit} characters")
    return v


def _link(v):
    v = _clean(v, 1000)
    if v and not re.match(r"^https?://", v, re.I):
        raise ValueError("a link must start with http:// or https://")
    return v


def _date(v):
    if v in (None, ""):
        return None
    datetime.date.fromisoformat(v)
    return v


def _when(v):
    if v in (None, ""):
        return None
    datetime.datetime.fromisoformat(v)
    return v[:16]


Money = Optional[float]
Status = Literal["choose", "measure", "buy", "ordered", "bought", "installed", "dropped"]
Source = Literal["buy", "gift", "have"]


class Text(BaseModel):
    @field_validator("name", "title", "text", "what", check_fields=False)
    @classmethod
    def _required(cls, v):
        v = _clean(v, 300)
        if v is not None and not v:
            raise ValueError("can't be empty")
        return v

    @field_validator("notes", check_fields=False)
    @classmethod
    def _notes(cls, v):
        return _clean(v, 2000)

    @field_validator("store", "house", "lot", "for_item", "result", check_fields=False)
    @classmethod
    def _short(cls, v):
        return _clean(v, 300)

    @field_validator("link", "url", check_fields=False)
    @classmethod
    def _links(cls, v):
        return _link(v)


class RoomIn(Text):
    name: str
    notes: str = ""


class RoomPatch(Text):
    name: Optional[str] = None
    notes: Optional[str] = None


class RoomOrder(BaseModel):
    ids: List[int]


class ItemIn(Text):
    room_id: int
    name: str
    status: Status = "choose"
    source: Source = "buy"
    qty: int = Field(1, ge=1, le=999)
    price: Money = Field(None, ge=0, le=1_000_000)
    paid: Money = Field(None, ge=0, le=1_000_000)
    store: str = ""
    link: str = ""
    notes: str = ""
    measures: List[str] = []


class ItemPatch(Text):
    room_id: Optional[int] = None
    name: Optional[str] = None
    status: Optional[Status] = None
    source: Optional[Source] = None
    qty: Optional[int] = Field(None, ge=1, le=999)
    price: Money = Field(None, ge=0, le=1_000_000)
    paid: Money = Field(None, ge=0, le=1_000_000)
    store: Optional[str] = None
    link: Optional[str] = None
    notes: Optional[str] = None
    status_date: Optional[str] = None

    @field_validator("status_date")
    @classmethod
    def _sd(cls, v):
        return _date(v)


class AltIn(Text):
    name: str
    price: Money = Field(None, ge=0, le=1_000_000)
    store: str = ""
    link: str = ""
    notes: str = ""


class AltPatch(Text):
    name: Optional[str] = None
    price: Money = Field(None, ge=0, le=1_000_000)
    store: Optional[str] = None
    link: Optional[str] = None
    notes: Optional[str] = None


class UseAlt(BaseModel):
    alternate_id: int
    status: Optional[Status] = None
    remove_decision: Optional[int] = None


class DecisionIn(Text):
    text: str
    date: Optional[str] = None
    item_id: Optional[int] = None

    @field_validator("date")
    @classmethod
    def _d(cls, v):
        return _date(v)


class DecisionPatch(Text):
    text: Optional[str] = None
    date: Optional[str] = None

    @field_validator("date")
    @classmethod
    def _d(cls, v):
        return _date(v)


class MeasureIn(Text):
    room_id: int
    item_id: Optional[int] = None
    what: str


class MeasurePatch(Text):
    what: Optional[str] = None
    result: Optional[str] = None


class Tick(BaseModel):
    item_id: int
    in_cart: bool


class Finish(BaseModel):
    store: Optional[str] = None


class Ids(BaseModel):
    ids: List[int]


AuctionStatus = Literal["watching", "bid", "won", "lost", "passed"]


class AuctionIn(Text):
    title: str
    lot: str = ""
    url: str = ""
    house: str = ""
    room_id: Optional[int] = None
    item_id: Optional[int] = None
    for_item: str = ""
    closes_at: Optional[str] = None
    current_bid: Money = Field(None, ge=0, le=1_000_000)
    max_bid: Money = Field(None, ge=0, le=1_000_000)
    status: AuctionStatus = "watching"
    notes: str = ""

    @field_validator("closes_at")
    @classmethod
    def _c(cls, v):
        return _when(v)


class AuctionPatch(Text):
    title: Optional[str] = None
    lot: Optional[str] = None
    url: Optional[str] = None
    house: Optional[str] = None
    room_id: Optional[int] = None
    item_id: Optional[int] = None
    for_item: Optional[str] = None
    closes_at: Optional[str] = None
    current_bid: Money = Field(None, ge=0, le=1_000_000)
    max_bid: Money = Field(None, ge=0, le=1_000_000)
    status: Optional[AuctionStatus] = None
    notes: Optional[str] = None

    @field_validator("closes_at")
    @classmethod
    def _c(cls, v):
        return _when(v)


class SettingsIn(BaseModel):
    premium_pct: Optional[float] = Field(None, ge=0, le=100)
    tax_pct: Optional[float] = Field(None, ge=0, le=100)


class ImportIn(BaseModel):
    data: dict
    mode: Literal["merge", "replace"] = "merge"
    confirm: Optional[str] = None


def _set(model):
    """Only the fields the client sent (so null can clear a price but a missing field leaves it alone)."""
    return model.model_dump(exclude_unset=True)


def _check_links(room_id=None, item_id=None):
    if room_id is not None and not db.one("SELECT id FROM rooms WHERE id=?", (room_id,)):
        raise HTTPException(404, "That room is gone.")
    if item_id is not None and not db.one("SELECT id FROM items WHERE id=?", (item_id,)):
        raise HTTPException(404, "That item is gone.")


# ── Routes ─────────────────────────────────────────────────────────────────────────────────────────────────────────

@app.get("/api/state")
def state():
    return house.state()


@app.get("/api/rev")
def rev():
    """A number that changes on every write: the page polls this and reloads the state only when it moved."""
    return {"rev": db.rev()}


@app.post("/api/rooms")
def add_room(body: RoomIn):
    return house.add_room(body.name, body.notes)


@app.patch("/api/rooms/{room_id}")
def patch_room(room_id: int, body: RoomPatch):
    return house.patch_room(room_id, _set(body))


@app.post("/api/rooms/order")
def order_rooms(body: RoomOrder):
    house.order_rooms(body.ids)
    return {"ok": True}


@app.delete("/api/rooms/{room_id}")
def delete_room(room_id: int):
    house.delete_room(room_id)
    return {"ok": True}


@app.post("/api/items")
def add_item(body: ItemIn):
    return house.add_item(body.model_dump())


@app.patch("/api/items/{item_id}")
def patch_item(item_id: int, body: ItemPatch):
    return house.patch_item(item_id, _set(body))


@app.delete("/api/items/{item_id}")
def delete_item(item_id: int):
    house.delete_item(item_id)
    return {"ok": True}


@app.post("/api/items/{item_id}/alternates")
def add_alternate(item_id: int, body: AltIn):
    return house.add_alternate(item_id, body.model_dump())


@app.patch("/api/alternates/{alt_id}")
def patch_alternate(alt_id: int, body: AltPatch):
    return house.patch_alternate(alt_id, _set(body))


@app.delete("/api/alternates/{alt_id}")
def delete_alternate(alt_id: int):
    return house.delete_alternate(alt_id)


@app.post("/api/items/{item_id}/use-alternate")
def use_alternate(item_id: int, body: UseAlt):
    return house.use_alternate(item_id, body.alternate_id, body.status, body.remove_decision)


@app.post("/api/rooms/{room_id}/decisions")
def add_decision(room_id: int, body: DecisionIn):
    return house.add_decision(room_id, body.text, body.date, body.item_id)


@app.patch("/api/decisions/{dec_id}")
def patch_decision(dec_id: int, body: DecisionPatch):
    return house.patch_decision(dec_id, _set(body))


@app.delete("/api/decisions/{dec_id}")
def delete_decision(dec_id: int):
    house.delete_decision(dec_id)
    return {"ok": True}


@app.post("/api/measures")
def add_measure(body: MeasureIn):
    return house.add_measure(body.room_id, body.what, body.item_id)


@app.patch("/api/measures/{measure_id}")
def patch_measure(measure_id: int, body: MeasurePatch):
    return house.patch_measure(measure_id, _set(body))


@app.delete("/api/measures/{measure_id}")
def delete_measure(measure_id: int):
    house.delete_measure(measure_id)
    return {"ok": True}


@app.post("/api/shop/tick")
def tick(body: Tick):
    return house.tick(body.item_id, body.in_cart)


@app.post("/api/shop/finish")
def finish(body: Finish):
    return {"ids": house.finish_trip(body.store)}


@app.post("/api/shop/undo-finish")
def undo_finish(body: Ids):
    house.undo_finish(body.ids)
    return {"ok": True}


@app.post("/api/auctions")
def add_auction(body: AuctionIn):
    _check_links(body.room_id, body.item_id)
    return house.add_auction(body.model_dump())


@app.patch("/api/auctions/{aid}")
def patch_auction(aid: int, body: AuctionPatch):
    f = _set(body)
    _check_links(f.get("room_id"), f.get("item_id"))
    return house.patch_auction(aid, f)


@app.delete("/api/auctions/{aid}")
def delete_auction(aid: int):
    house.delete_auction(aid)
    return {"ok": True}


@app.put("/api/settings")
def put_settings(body: SettingsIn):
    return house.save_settings(_set(body))


@app.post("/api/import/preview")
def import_preview(body: ImportIn):
    clean, problems = importer.validate(body.data)
    if problems:
        return {"ok": False, "problems": problems[:50], "more": max(0, len(problems) - 50)}
    return {"ok": True, "plan": importer.plan(clean, body.mode)}


@app.post("/api/import")
def import_apply(body: ImportIn):
    clean, problems = importer.validate(body.data)
    if problems:
        raise HTTPException(422, "The file has problems; check them in the preview first.")
    if body.mode == "replace" and body.confirm != "replace":
        raise HTTPException(400, "Replacing everything needs confirm: \"replace\".")
    return importer.apply(clean, body.mode)


@app.post("/api/sample")
def load_sample():
    """Adds the sample house (merge, so nothing already in the app changes)."""
    with open(os.path.join(HERE, "sample_data.json"), encoding="utf-8") as f:
        clean, problems = importer.validate(json.load(f))
    if problems:
        raise HTTPException(500, "The sample data is broken: " + problems[0])
    return importer.apply(clean, "merge")


@app.get("/api/export")
def export():
    body = json.dumps(importer.export(), indent=2)
    name = f"house-projects-{datetime.date.today().isoformat()}.json"
    return Response(body, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})
