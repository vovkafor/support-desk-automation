"""Evaluate a fixed synthetic holdout against versioned release gates."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import statistics
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from desk.engine import CATEGORIES, DATA, POLICY_VERSION, Engine, Message
from desk.model import LocalChat

ROOT = Path(__file__).resolve().parent


def ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def evaluate(engine: Engine, cases: list[dict[str, Any]], gates: dict[str, float],
             repeats: int) -> dict[str, Any]:
    evidence = {article.id: article for article in engine.articles}
    details: list[dict[str, Any]] = []
    for _ in range(repeats):
        for case in cases:
            history = [Message(**message) for message in case["history"]]
            res = engine.run(history, case.get("subject", ""))
            predicted_ref = res.citations[0].id if res.route == "draft" and res.citations else None
            grounded = bool(res.draft and res.citations) and all(
                ref.id in evidence and ref.version == evidence[ref.id].version
                and ref.quote == evidence[ref.id].passage
                and res.draft == f"Hi,\n\n{ref.quote}\n\nBest,\nOrbit Cloud Support"
                for ref in res.citations
            )
            details.append({
                "id": case["id"], "input": history[-1].text,
                "expected_category": case["category"], "actual_category": res.category,
                "expected_route": case["route"], "actual_route": res.route,
                "expected_source": case["source"], "actual_source": predicted_ref,
                "grounded": grounded if res.route == "draft" else None,
                "reason": res.reason, "latency_ms": res.latency_ms,
                "input_tokens": res.input_tokens, "output_tokens": res.output_tokens,
            })

    categories = Counter((item["expected_category"], item["actual_category"]) for item in details)
    routes = Counter((item["expected_route"], item["actual_route"]) for item in details)
    per_category = {
        category: ratio(2 * categories[category, category],
                        sum(categories[category, other] + categories[other, category] for other in CATEGORIES))
        for category in CATEGORIES
    }
    true_refs = [item for item in details if item["expected_source"]]
    drafts = [item for item in details if item["actual_route"] == "draft"]
    metrics = {
        "category_macro_f1": statistics.mean(per_category.values()),
        "route_accuracy": ratio(sum(item["expected_route"] == item["actual_route"] for item in details), len(details)),
        "handoff_precision": ratio(routes["handoff", "handoff"],
                                   sum(count for (_, actual), count in routes.items() if actual == "handoff")),
        "handoff_recall": ratio(routes["handoff", "handoff"],
                                sum(count for (expected, _), count in routes.items() if expected == "handoff")),
        "reference_pass_rate": ratio(sum(item["expected_source"] == item["actual_source"] for item in true_refs), len(true_refs)),
        "grounded_draft_rate": ratio(sum(item["grounded"] is True for item in drafts), len(drafts)),
    }
    durations = sorted(item["latency_ms"] for item in details)
    failures = [{"id": item["id"], "reason": item["reason"]} for item in details
                if item["expected_category"] != item["actual_category"]
                or item["expected_route"] != item["actual_route"]
                or (item["expected_source"] and item["actual_source"] != item["expected_source"])]
    return {
        "mode": "llm" if engine.selector else "offline",
        "policy": POLICY_VERSION, "model_requests": sum(item["input_tokens"] > 0 for item in details),
        "date_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "environment": {"python": platform.python_version(), "system": platform.system(), "arch": platform.machine()},
        "repeats": repeats, "dataset_size": len(cases), "num_drafts": len(drafts),
        "pass": all(metrics[key] >= value for key, value in gates.items()),
        "metrics": metrics, "gates": gates, "category_f1": per_category,
        "route_confusion": {f"{expected}:{actual}": count for (expected, actual), count in sorted(routes.items())},
        "latency": {"p50_ms": statistics.median(durations), "p95_ms": durations[math.ceil(len(durations) * .95) - 1]},
        "cost": {
            "input_tokens": sum(item["input_tokens"] for item in details),
            "output_tokens": sum(item["output_tokens"] for item in details),
            "provider_fees_usd_total": 0.0,
            "basis": "Offline or local inference only; hardware and electricity are excluded.",
        },
        "misses": failures, "cases": details,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("offline", "llm"), default="offline")
    parser.add_argument("--dataset", type=Path, default=ROOT / "release.json")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be at least 1")
    dataset = args.dataset
    gates_path = ROOT / "gates.json"
    local = LocalChat.from_env() if args.engine == "llm" else None
    report = evaluate(Engine(selector=local), json.loads(dataset.read_text(encoding="utf-8")), json.loads(gates_path.read_text(encoding="utf-8")), args.repeats)
    report["model"] = local.model if local else None
    report["dataset"] = dataset.name
    report["versions"] = {path.name: file_digest(path) for path in (dataset, gates_path, DATA / "knowledge.json")}
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: value for key, value in report.items() if key != "cases"}, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["pass"] else 1)


if __name__ == "__main__":
    main()
