"""rag service — answers questions over a small grounded corpus.

Exposes:
- POST /rag/answer — RAG answer endpoint
- GET  /metrics    — Prometheus text format

Honors Track — TODO implementations required.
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

SERVICE = os.environ.get("SERVICE_NAME", "rag")
app = FastAPI()

# Structured logger -- emits one JSON line per request that includes the
# X-Request-ID so cross-service logs can be joined by id (Task 4 in the
# learner guide).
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


class AnswerIn(BaseModel):
    question: str


@app.post("/rag/answer")
def answer(payload: AnswerIn) -> dict:
    """RAG answer over a small grounded corpus."""
    corpus = [
        {
            "title": "Transformer Attention Mechanism",
            "text": "Transformer attention is a mechanism that allows models to focus on different parts of the input. The self-attention mechanism computes query, key, and value representations, then uses softmax over scaled dot products to compute attention weights.",
            "source": "ml-fundamentals"
        },
        {
            "title": "Micro vs Macro F1",
            "text": "Micro F1 averages precision and recall across all classes treating every instance equally. Macro F1 averages F1 scores per class equally. Use macro F1 when classes are imbalanced and you care about minority classes.",
            "source": "ml-metrics"
        },
        {
            "title": "Latency vs Load Profiling",
            "text": "Latency profiling measures how response time varies with input. Load profiling measures how the system scales with concurrent requests. Both are essential for inference services to understand bottlenecks.",
            "source": "ml-ops"
        },
        {
            "title": "Prometheus Histograms vs Summaries",
            "text": "Prometheus histograms pre-compute quantiles and are aggregatable across servers. Summaries compute quantiles on the client and cannot be aggregated. Use histograms for distributed systems.",
            "source": "observability"
        },
        {
            "title": "Multi-Agent Router Pattern",
            "text": "A router in a multi-agent system acts as a tool selector, classifying incoming requests and dispatching them to the appropriate agent or service. This is the foundational pattern for orchestrated AI systems.",
            "source": "agent-patterns"
        },
        {
            "title": "RAG Grounding Rate",
            "text": "RAG grounding rate is the fraction of generated answers supported by at least one retrieved document. It is computed by checking if the answer cites a retrieved source and is a key metric for evaluating RAG quality.",
            "source": "rag-evaluation"
        },
        {
            "title": "Vector vs Keyword Retrieval",
            "text": "Keyword retrieval (BM25, TF-IDF) uses term overlap and is fast and interpretable. Vector retrieval uses dense embeddings and semantic similarity, capturing meaning better but requiring more compute. Hybrid approaches combine both.",
            "source": "retrieval"
        }
    ]

    # Keyword-overlap retrieval: pick doc with most word overlap
    question_words = set(payload.question.lower().split())
    best_doc = None
    best_overlap = 0

    for doc in corpus:
        doc_words = set(doc["text"].lower().split())
        overlap = len(question_words & doc_words)
        if overlap > best_overlap:
            best_overlap = overlap
            best_doc = doc

    # If no significant overlap, return the canonical decline
    if best_overlap == 0:
        return {
            "answer": "I cannot answer this from the available sources.",
            "sources": []
        }

    return {
        "answer": best_doc["text"],
        "sources": [best_doc["source"]]
    }


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
