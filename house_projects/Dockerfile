# Python 3.12: every pinned package has a prebuilt aarch64 wheel (or is pure Python), so nothing compiles on the Green.
FROM python:3.12-slim-bookworm

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# The add-on folder is the build context, so the shared design system comes in with everything else
# (static/ds/ is a copy of design/ made by scripts/sync_design.py).
COPY . .

RUN chmod +x run.sh

EXPOSE 8507

CMD ["./run.sh"]
