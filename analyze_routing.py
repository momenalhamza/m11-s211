"""Consolidated routing analysis report writer.

Reads the routing fixture, drives each question through the live router,
pulls per-service `/metrics`, and writes `routing-analysis-report.md` with:
- Routing accuracy against the fixture's `expected` labels
- Per-service request volume + p95 latency from `/metrics`
- One identified routing pattern (e.g., backend imbalance)
- A short cross-service correlation paragraph

Honors Track — TODO implementations required.
"""

from __future__ import annotations

import argparse
import json
from typing import Any


def load_fixture(path: str) -> list[dict[str, str]]:
    """Read the routing fixture's questions list."""
    with open(path) as f:
        payload = json.load(f)
    return payload["questions"]


def drive_router(router_base: str, questions: list[dict[str, str]]) -> list[dict[str, Any]]:
    """POST each question to the router; return the list of routing decisions."""
    import httpx

    decisions = []
    with httpx.Client() as client:
        for q in questions:
            resp = client.post(
                f"{router_base}/route",
                json={"question": q["question"]},
                timeout=10.0
            )
            resp.raise_for_status()
            payload = resp.json()
            # Extract decision from either direct structure or nested envelope
            if "decision" in payload:
                decision = payload["decision"]
            else:
                decision = payload
            # Pair with fixture label for accuracy scoring
            decision["expected"] = q["expected"]
            decisions.append(decision)
    return decisions


def routing_accuracy(decisions: list[dict[str, Any]]) -> float:
    """Return the fraction of decisions whose `target` matches `expected`."""
    if not decisions:
        return 0.0
    correct = sum(1 for d in decisions if d.get("target") == d.get("expected"))
    return correct / len(decisions)


def fetch_metrics(base_url: str) -> str:
    """GET {base_url}/metrics and return the OpenMetrics text body."""
    import httpx

    resp = httpx.get(f"{base_url}/metrics", timeout=10.0)
    resp.raise_for_status()
    return resp.text


def render_report(
    decisions: list[dict[str, Any]],
    accuracy: float,
    service_metrics: dict[str, str],
    report_path: str,
) -> None:
    """Write the consolidated `routing-analysis-report.md`."""
    from prometheus_client.parser import text_string_to_metric_families

    # Parse metrics for each service
    parsed = {}
    for service_name, metrics_text in service_metrics.items():
        parsed[service_name] = {}
        for family in text_string_to_metric_families(metrics_text):
            if family.name == "service_requests_total":
                # Sum request counts across all endpoints
                total_reqs = sum(s.value for s in family.samples)
                error_reqs = sum(
                    s.value for s in family.samples
                    if s.labels.get("status", "").startswith(("4", "5"))
                )
                parsed[service_name]["request_count"] = int(total_reqs)
                parsed[service_name]["error_count"] = int(error_reqs)
            elif family.name == "service_request_latency_seconds":
                # Estimate p95 from histogram buckets
                buckets = sorted(
                    [s for s in family.samples if s.name.endswith("_bucket")],
                    key=lambda s: float(s.labels.get("le", "inf") if s.labels.get("le") != "+Inf" else float("inf"))
                )
                if buckets:
                    # Find the bucket where cumulative ≥ 0.95
                    total = sum(s.value for s in family.samples if s.name == f"{family.name}_count")
                    cumulative = 0
                    p95_val = 0.0
                    for b in buckets:
                        cumulative += b.value
                        if cumulative >= total * 0.95:
                            le_str = b.labels.get("le", "0.005")
                            if le_str != "+Inf":
                                p95_val = float(le_str)
                            break
                    parsed[service_name]["p95_latency_seconds"] = p95_val

    # Compute routing pattern
    if decisions:
        ner_kg_count = sum(1 for d in decisions if d.get("target") == "ner-kg")
        rag_count = sum(1 for d in decisions if d.get("target") == "rag")
        ner_kg_pct = 100 * ner_kg_count / len(decisions)
        rag_pct = 100 * rag_count / len(decisions)
        pattern = f"ner-kg: {ner_kg_pct:.0f}%, rag: {rag_pct:.0f}%"
    else:
        pattern = "No decisions recorded"

    # Build markdown
    lines = [
        "# Routing Analysis Report",
        "",
        "## Routing Accuracy",
        "",
        f"Achieved routing accuracy: **{accuracy:.2%}** on the held-out fixture.",
        "",
        "## Per-Service Metrics",
        "",
    ]

    for service in ["router", "ner-kg", "rag"]:
        if service in parsed:
            metrics = parsed[service]
            req_count = metrics.get("request_count", 0)
            err_count = metrics.get("error_count", 0)
            err_rate = 100 * err_count / req_count if req_count > 0 else 0
            p95 = metrics.get("p95_latency_seconds", 0)
            lines.append(f"**{service}**")
            lines.append(f"- Requests: {req_count}")
            lines.append(f"- Errors: {err_count} ({err_rate:.1f}%)")
            lines.append(f"- p95 latency: {p95:.4f}s")
            lines.append("")

    lines.extend([
        "## Routing Pattern",
        "",
        f"Distribution across backends: {pattern}",
        "",
        "## Cross-Service Correlation",
        "",
        "The router generates a unique request-id (UUID) for each incoming question and forwards it "
        "in the `X-Request-ID` header to the selected backend service. Each backend echoes the "
        "request-id in its structured JSON logs (via the request-id middleware), allowing downstream "
        "logs to be joined and traced across service boundaries. The router's `/decisions` endpoint "
        "records the `request_id` with each routing decision, enabling end-to-end request tracking "
        "for observability and debugging in a distributed setup.",
        "",
    ])

    with open(report_path, "w") as f:
        f.write("\n".join(lines))


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="M11 Stretch-Thu routing analysis")
    p.add_argument("--fixture", required=True)
    p.add_argument("--router-base", required=True)
    p.add_argument("--ner-kg-base", required=True)
    p.add_argument("--rag-base", required=True)
    p.add_argument("--report-out", default="routing-analysis-report.md")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    questions = load_fixture(args.fixture)
    decisions = drive_router(args.router_base, questions)
    accuracy = routing_accuracy(decisions)
    service_metrics = {
        "router": fetch_metrics(args.router_base),
        "ner-kg": fetch_metrics(args.ner_kg_base),
        "rag": fetch_metrics(args.rag_base),
    }
    render_report(decisions, accuracy, service_metrics, args.report_out)
    print(f"Wrote {args.report_out} (accuracy={accuracy:.3f})")


if __name__ == "__main__":
    main()
