# Monolith vs Microservice: The M11 Router Decomposition

## What the 3-Service Split Bought Us

**Independent scaling and deployment.** The `ner-kg`, `rag`, and `router` services can now scale and be deployed independently. If NER-KG queries spike, we scale that container without redeploying RAG or the router. This mirrors the capstone's multi-agent pattern: a single orchestrator (router) dispatches to specialized agents (backends) based on request type.

**Isolated failure domains.** A crash in the `rag` service (e.g., an edge case in corpus search) no longer brings down entity extraction or the router's routing logic. Failures are contained and can be debugged in isolation.

**Clear ownership boundaries.** Each service has a single responsibility: NER-KG handles entity/KG questions, RAG handles open-ended factual questions, Router handles routing logic. This aligns with the capstone's tool-selection pattern where an orchestrator routes to specialized tools.

**Observability by design.** Per-service `/metrics` endpoints and per-decision logs with request-id propagation make debugging production behavior tractable. A single request-id can now trace across three services, revealing bottlenecks and failures at service boundaries.

## What It Cost

**Network latency.** Every routed question now crosses the network (router→backend). A monolith would handle this in-process. At scale, network hops accumulate; this simple decomposition adds ~1-5ms per request.

**Distributed-tracing complexity.** In a monolith, a Python stack trace is linear and local. In three services, understanding a failure requires joining logs by request-id, parsing OpenMetrics from multiple endpoints, and correlating events across time. The tracing boilerplate (request-id middleware, structured logging, /metrics endpoints) now lives in all three services instead of one.

**Duplicated instrumentation.** The request-id middleware, Prometheus Counter/Histogram setup, and JSON logging pattern are copy-pasted into each service. This is intentional (each service is independently deployable) but it's a tax on code maintenance.

**Harder local development.** Running the full system locally requires `docker compose`, three containers, and manual healthcheck waits. A monolith runs with a single `python main.py`. This is a tradeoff: we gain production-grade observability patterns but lose the simplicity of local dev.

## When to Use Each Approach

Use a **monolith** when: your system is small, teams are tightly integrated, failure isolation doesn't matter, and you care more about fast iteration than operational scalability.

Use **microservices** (as here) when: you have distinct failure modes to isolate (NER crashes shouldn't break RAG), teams own separate components, independent scaling matters, or you're building toward a multi-agent orchestrator where tool selection and routing are first-class concerns.

This decomposition sits in the middle: it's not a full microservice architecture (no service discovery, no load balancers, no async job queues), but it's beyond a monolith in observability and isolation. It's the right granularity for the capstone, where the router (orchestrator) selects tools (services) based on request type—a pattern that scales to many agents.
