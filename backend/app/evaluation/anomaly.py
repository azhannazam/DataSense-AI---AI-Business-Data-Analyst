"""Scores the detectors against the planted anomalies. No model is involved."""

import sys
from collections import Counter
from pathlib import Path
from typing import Any

from app.anomaly.common import Thresholds
from app.anomaly.runner import STANDARD, Located, Scan, Source, run

LIMITS = (3.0, 3.5, 4.0)
DEFAULT = 3.5

Truth = list[dict[str, Any]]


def matches(truth: dict[str, Any], item: Located) -> bool:
    """Same detector, table and column, and the same period, rows or value."""
    f = item.finding
    if (truth["detector"], truth["table"], truth["column"]) != (f.detector, item.table, f.column):
        return False
    if "start" in truth:
        return bool(f.start and f.end and f.start <= truth["end"] and f.end >= truth["start"])
    if "value" in truth:
        return bool(f.context.get("value") == truth["value"])
    return bool(set(truth["row_ids"]) & set(f.row_ids))


def scores(hit: int, found_true: int, false: int, planted: int) -> dict[str, Any]:
    precision = found_true / (found_true + false) if found_true + false else None
    recall = hit / planted if planted else None
    f1 = 2 * precision * recall / (precision + recall) if precision and recall else 0.0 if planted and found_true + false else None
    return {"planted": planted, "found": hit, "missed": planted - hit, "false_positives": false, "precision": precision,
            "recall": recall, "f1": f1}


def evaluate(path: Path, sources: list[Source], truth: Truth, limit: float) -> list[dict[str, Any]]:
    """One record per planted anomaly (TP or FN) and one per finding that matches none (FP)."""
    outcome = run(path, sources, Scan(), Thresholds(mad=limit, time_series=limit), most=sys.maxsize)  # every false alarm counts
    out = []
    for t in truth:
        found = [x for x in outcome.found if matches(t, x)]
        out.append({"detector": t["detector"], "outcome": "TP" if found else "FN", "expected": t, "findings": len(found),
                    "explanation": found[0].finding.explanation if found else None})
    for x in outcome.found:
        if not any(matches(t, x) for t in truth):
            f = x.finding
            out.append({"detector": f.detector, "outcome": "FP", "expected": None, "findings": 1, "explanation": f.explanation,
                        "column": f.column, "table": x.table, "score": round(f.score, 2)})
    return out


def metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Per detector and in total. Precision counts findings; recall counts planted anomalies."""
    def of(chosen: list[dict[str, Any]]) -> dict[str, Any]:
        kinds = Counter(r["outcome"] for r in chosen)
        true = sum(r["findings"] for r in chosen if r["outcome"] == "TP")
        return scores(kinds["TP"], true, kinds["FP"], kinds["TP"] + kinds["FN"])

    return {"overall": of(records), "by_detector": {d: of(mine) for d in STANDARD if (mine := [r for r in records if r["detector"] == d])}}
