"""A front door for the classic (Streamlit) screens.

Streamlit can't check who is calling, and inside Home Assistant its port can be reached by every other add-on. So
the add-on starts Streamlit listening inside its own container only, and this listens on the add-on's port in its
place: a connection from Home Assistant's ingress proxy is passed straight through, anything else is closed
unanswered. The classic screens are therefore reachable through Home Assistant only (web/access.py explains why).
"""
from __future__ import annotations

import asyncio
import contextlib
import signal

from web import access


def allowed(peer: str) -> bool:
    return peer == access.INGRESS


async def _copy(reader, writer) -> None:
    """One direction of a connection."""
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
        writer.write_eof()  # the sender has finished; the answer may still be on its way back
    except OSError:
        writer.close()  # broken: closing ends the other direction too


async def serve(port: int, inner: int, allow=allowed, host: str = "0.0.0.0"):
    """Listen on `port`; pass allowed callers through to 127.0.0.1:`inner`."""
    async def handle(reader, writer):
        peer = (writer.get_extra_info("peername") or ("",))[0]
        if not allow(peer):
            writer.close()
            return
        try:
            up_reader, up_writer = await asyncio.open_connection("127.0.0.1", inner)
        except OSError:
            writer.close()  # Streamlit is still starting; the browser tries again
            return
        try:
            await asyncio.gather(_copy(reader, up_writer), _copy(up_reader, writer))
        finally:
            for w in (up_writer, writer):
                with contextlib.suppress(Exception):
                    w.close()

    return await asyncio.start_server(handle, host, port)


def run(port: int, inner: int, child) -> int:
    """Serve until the classic app (`child`, a Popen) exits, and stop it when the add-on is stopped.
    Returns its exit code."""
    async def main():
        server = await serve(port, inner)
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, child.terminate)
        async with server:
            return await loop.run_in_executor(None, child.wait)

    return asyncio.run(main())
