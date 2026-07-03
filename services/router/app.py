"""router service — classifies a question and forwards to the right backend.

Exposes:
- POST /route      — classify + forward; returns the backend's response plus the routing decision
- GET  /metrics    — Prometheus text format
- GET  /decisions  — recent routing decisions (in-memory log, for analyze_routing.py)

Honors Track — TODO implementations required. The starter wires the FastAPI
surface, instrumentation, the shared request-id header, and the in-memory
decision log; learners implement the classifier and the backend call.
"""

from __future__ import annotations

import os
import time
import uuid
from collections import deque
from typing import Literal

import httpx
from fastapi import FastAPI, Request
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel
from starlette.responses import Response

SERVICE = os.environ.get("SERVICE_NAME", "router")
NER_KG_URL = os.environ.get("NER_KG_URL", "http://ner-kg:8000")
RAG_URL = os.environ.get("RAG_URL", "http://rag:8000")

app = FastAPI()

REQUESTS = Counter(
    "service_requests_total", "Requests per endpoint", ["service", "endpoint", "status"]
)
LATENCY = Histogram(
    "service_request_latency_seconds",
    "Request latency by endpoint",
    ["service", "endpoint"],
)
ROUTING_DECISIONS = Counter(
    "router_decisions_total", "Routing decisions by target backend", ["target"]
)

# In-memory routing decision log. Bounded to keep memory predictable in CI.
_DECISIONS: deque[dict] = deque(maxlen=1000)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    request.state.request_id = request_id
    start = time.perf_counter()
    response = await call_next(request)
    LATENCY.labels(SERVICE, request.url.path).observe(time.perf_counter() - start)
    REQUESTS.labels(SERVICE, request.url.path, str(response.status_code)).inc()
    response.headers["x-request-id"] = request_id
    return response


class RouteIn(BaseModel):
    question: str


Target = Literal["ner-kg", "rag"]


def classify_question(question: str) -> Target:
    """Rule-based classifier: NER/KG keywords → 'ner-kg'; else 'rag'."""
    q_lower = question.lower()
    ner_kg_triggers = [
        "extract", "entit", "organization", "product",
        "acquir", "supplier", "parent compan", "knowledge graph"
    ]
    for trigger in ner_kg_triggers:
        if trigger in q_lower:
            return "ner-kg"
    return "rag"


async def forward_to_backend(target: Target, question: str, request_id: str) -> dict:
    """Forward the question to the chosen backend; return its JSON.

    On backend failure, gracefully degrade and return an error response instead of
    propagating the exception — this allows the router to still record its routing
    decision and respond with 200, even if the backend is unreachable.
    """
    headers = {"x-request-id": request_id}

    try:
        async with httpx.AsyncClient() as client:
            if target == "rag":
                resp = await client.post(
                    f"{RAG_URL}/rag/answer",
                    json={"question": question},
                    headers=headers,
                    timeout=5.0
                )
                resp.raise_for_status()
                return resp.json()
            else:  # target == "ner-kg"
                # Heuristic: KG-shaped questions → /kg/query; else /extract
                kg_triggers = ["knowledge graph", "supplier", "acquir", "parent"]
                use_kg = any(t in question.lower() for t in kg_triggers)

                if use_kg:
                    resp = await client.post(
                        f"{NER_KG_URL}/kg/query",
                        json={"cypher": question},
                        headers=headers,
                        timeout=5.0
                    )
                else:
                    resp = await client.post(
                        f"{NER_KG_URL}/extract",
                        json={"text": question},
                        headers=headers,
                        timeout=5.0
                    )
                resp.raise_for_status()
                return resp.json()
    except httpx.HTTPError as e:
        # Backend unreachable or returned an error — return a graceful error response
        # so the router still responds with 200 and records the routing decision.
        return {
            "error": "backend_unreachable",
            "target": target,
            "detail": str(e)
        }


@app.post("/route")
async def route(payload: RouteIn, request: Request) -> dict:
    request_id = request.state.request_id
    target = classify_question(payload.question)
    ROUTING_DECISIONS.labels(target).inc()
    backend_response = await forward_to_backend(target, payload.question, request_id)
    decision = {
        "request_id": request_id,
        "question": payload.question,
        "target": target,
        "ts": time.time(),
    }
    _DECISIONS.append(decision)
    return {"decision": decision, "backend_response": backend_response}


@app.get("/decisions")
def decisions(limit: int = 1000) -> dict:
    return {"decisions": list(_DECISIONS)[-limit:]}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
