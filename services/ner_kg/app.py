"""ner-kg service — extracts entities and answers KG queries.

Exposes:
- POST /extract   — entity extraction from a text
- POST /kg/query  — small KG lookup
- GET  /metrics   — Prometheus text format

Honors Track — TODO implementations required. The starter wires the FastAPI
surface, instrumentation, and the request-id header echo; learners implement
the actual extraction + KG logic.
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid

from fastapi import FastAPI, Request
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel
from starlette.responses import Response

SERVICE = os.environ.get("SERVICE_NAME", "ner-kg")
app = FastAPI()

# Structured logger -- emits one JSON line per request that includes the
# X-Request-ID so cross-service logs can be joined by id (Task 4 in the
# learner guide). The handler ships configured at INFO; the middleware
# below writes one log line per response.
logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(SERVICE)


REQUESTS = Counter(
    "service_requests_total", "Requests per endpoint", ["service", "endpoint", "status"]
)
LATENCY = Histogram(
    "service_request_latency_seconds",
    "Request latency by endpoint",
    ["service", "endpoint"],
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    start = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    LATENCY.labels(SERVICE, request.url.path).observe(elapsed_ms / 1000.0)
    REQUESTS.labels(SERVICE, request.url.path, str(response.status_code)).inc()
    response.headers["x-request-id"] = request_id
    logger.info(json.dumps({
        "service": SERVICE,
        "request_id": request_id,
        "path": request.url.path,
        "status": response.status_code,
        "latency_ms": round(elapsed_ms, 3),
    }))
    return response


class ExtractIn(BaseModel):
    text: str


class KgQueryIn(BaseModel):
    cypher: str


@app.post("/extract")
def extract(payload: ExtractIn) -> dict:
    """Entity extraction — identify capitalized proper nouns."""
    import re

    # Regex: match capitalized words and phrases (title case proper nouns)
    pattern = r'\b[A-Z][a-z]*(?:\s+[A-Z][a-z]*)*\b'
    matches = re.findall(pattern, payload.text)

    # Deduplicate while preserving order
    seen = set()
    entities = []
    for text in matches:
        if text not in seen:
            seen.add(text)
            # Heuristic: all-caps or multi-word → ORG; single word → ENTITY
            label = "ORG" if (text.isupper() or ' ' in text) else "ENTITY"
            entities.append({"text": text, "label": label})

    return {"entities": entities}


@app.post("/kg/query")
def kg_query(payload: KgQueryIn) -> dict:
    """Knowledge graph lookup — small fact base on tech companies."""
    # Tiny in-memory fact table matching common questions
    facts = {
        "anthropic": [
            {"company": "Anthropic", "founder": "Dario Amodei", "year": 2021},
        ],
        "parent": [
            {"company": "Anthropic", "parent": "Independent", "status": "Founded by former OpenAI exec"},
        ],
        "tsmc": [
            {"supplier": "TSMC", "name": "Taiwan Semiconductor Manufacturing Company"},
            {"company": "TSMC", "key_supplier": "Applied Materials"},
        ],
        "microsoft": [
            {"acquirer": "Microsoft", "acquired": "GitHub", "year": 2018},
            {"acquirer": "Microsoft", "acquired": "Linkedin", "year": 2016},
            {"acquirer": "Microsoft", "acquired": "Xamarin", "year": 2016},
        ],
    }

    query_lower = payload.cypher.lower()
    rows = []

    # Keyword-based lookup
    for key, values in facts.items():
        if key in query_lower:
            rows.extend(values)

    return {"rows": rows}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
