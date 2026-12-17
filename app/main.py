"""FastAPI wrapper. Recommends a carrier and books nothing.

The boundary matters: this service scores and explains. Booking a consignment costs
real money and is not idempotent, so the decision to book belongs to the system that
owns the shipment, with a person or an explicit policy behind it.
"""
from __future__ import annotations

import hmac
import os
from pathlib import Path

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse

from .lanes import (load_performance, load_rate_cards, load_serviceability,
                    load_shipments)
from .pipeline import run

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
MAX_BYTES = int(os.environ.get("LANE_MAX_BYTES", 8 * 1024 * 1024))

# Byte caps alone do not bound this endpoint. Allocation is shipments x rate cards,
# so a compliant 8 MB upload of very short rows still multiplies into far more work
# than the byte count suggests. These cap the rows, and the product of the two.
MAX_SHIPMENTS = int(os.environ.get("LANE_MAX_SHIPMENTS", 20_000))
MAX_RATE_CARDS = int(os.environ.get("LANE_MAX_RATE_CARDS", 2_000))
MAX_QUOTES = int(os.environ.get("LANE_MAX_QUOTES", 2_000_000))

TOKEN = os.environ.get("LANE_API_TOKEN")

app = FastAPI(
    title="lane-agent",
    version="0.1.0",
    description="Carrier selection on landed cost, not freight. Recommends; books nothing.",
)


def auth(authorization: str | None = Header(default=None)) -> None:
    if not TOKEN:
        return
    if not authorization or not hmac.compare_digest(authorization, f"Bearer {TOKEN}"):
        raise HTTPException(status_code=401, detail="unauthorized")


async def _read(f: UploadFile | None) -> str:
    """Read at most MAX_BYTES and refuse anything larger, rather than reading the
    whole upload and checking its size once it is already in memory.

    This is the last line of defence, not the first. Starlette has already parsed the
    multipart body by the time this runs, so a deployment must also cap the request
    body at the reverse proxy or in uvicorn (`--limit-max-requests`, `client_max_body_size`).
    The row caps below bound the work that follows.
    """
    if f is None:
        return ""
    data = await f.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(status_code=413, detail=f"file over {MAX_BYTES} bytes")
    return data.decode("utf-8", errors="replace")


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (Path(__file__).resolve().parent / "index.html").read_text()


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.get("/api/sample")
def sample() -> JSONResponse:
    return JSONResponse(
        run(
            load_shipments((SAMPLES / "shipments.csv").read_text()),
            load_rate_cards((SAMPLES / "rate_cards.csv").read_text()),
            load_performance((SAMPLES / "performance.csv").read_text()),
            load_serviceability((SAMPLES / "serviceability.csv").read_text()),
        )
    )


@app.post("/api/allocate", dependencies=[Depends(auth)])
async def api_allocate(
    shipments: UploadFile = File(...),
    rate_cards: UploadFile = File(...),
    performance: UploadFile | None = File(default=None),
    serviceability: UploadFile | None = File(default=None),
) -> JSONResponse:
    """Performance and serviceability are optional, and leaving them out is not free.

    Without performance every carrier is priced at baseline risk, which makes the
    ranking collapse back to freight. Without serviceability nothing is serviceable,
    which is the safe default and will return no winners.
    """
    s = load_shipments(await _read(shipments))
    c = load_rate_cards(await _read(rate_cards))
    if not s or not c:
        raise HTTPException(status_code=400, detail="shipments and rate_cards are both required")
    if len(s) > MAX_SHIPMENTS:
        raise HTTPException(status_code=413, detail=f"over {MAX_SHIPMENTS} shipments")
    if len(c) > MAX_RATE_CARDS:
        raise HTTPException(status_code=413, detail=f"over {MAX_RATE_CARDS} rate cards")
    # The product is what actually costs: one quote per shipment per same-zone card.
    if len(s) * len(c) > MAX_QUOTES:
        raise HTTPException(
            status_code=413,
            detail=f"{len(s)} shipments x {len(c)} rate cards exceeds {MAX_QUOTES} quotes; "
                   "split the batch",
        )
    p = load_performance(await _read(performance)) if performance else {}
    v = load_serviceability(await _read(serviceability)) if serviceability else {}
    return JSONResponse(run(s, c, p, v))
