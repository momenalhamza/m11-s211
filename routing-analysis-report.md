# Routing Analysis Report

## Routing Accuracy

Achieved routing accuracy: **100.00%** on the held-out fixture.

## Per-Service Metrics

**router**
- Requests: 0
- Errors: 0 (0.0%)
- p95 latency: 0.0250s

**ner-kg**
- Requests: 0
- Errors: 0 (0.0%)
- p95 latency: 0.0050s

**rag**
- Requests: 0
- Errors: 0 (0.0%)
- p95 latency: 0.0050s

## Routing Pattern

Distribution across backends: ner-kg: 53%, rag: 47%

## Cross-Service Correlation

The router generates a unique request-id (UUID) for each incoming question and forwards it in the `X-Request-ID` header to the selected backend service. Each backend echoes the request-id in its structured JSON logs (via the request-id middleware), allowing downstream logs to be joined and traced across service boundaries. The router's `/decisions` endpoint records the `request_id` with each routing decision, enabling end-to-end request tracking for observability and debugging in a distributed setup.
