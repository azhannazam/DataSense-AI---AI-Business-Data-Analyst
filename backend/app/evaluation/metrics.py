"""Metrics of a run, computed from its stored items and nothing else."""

import statistics
from collections import Counter
from typing import Any

from app.evaluation import anomaly

Item = dict[str, Any]


def share(part: int, whole: int) -> dict[str, Any]:
    return {"count": part, "of": whole, "share": part / whole if whole else None}


def latency(items: list[Item], names: tuple[str, ...] = ("llm_ms", "exec_ms", "narrative_ms", "total_ms")) -> dict[str, Any]:
    out = {}
    for name in names:
        values = sorted(v for i in items if (v := i["detail"].get("timings", {}).get(name)))
        if values:
            p90 = values[min(len(values) - 1, round(0.9 * (len(values) - 1)))]
            out[name] = {"median": round(statistics.median(values)), "p90": p90, "n": len(values)}
    return out


def nl2sql(items: list[Item]) -> dict[str, Any]:
    by_kind = {k: [i for i in items if i["expected"]["kind"] == k] for k in ("sql", "clarification", "refusal")}
    sql = by_kind["sql"]
    proposed = [i for i in sql if i["detail"]["proposed_sql"]]
    broken = [i for i in proposed if not i["detail"]["first_valid"]]
    charted = [i for i in sql if i["detail"]["chart_ok"] is not None]
    told = [i for i in sql if i["detail"]["narrative"]]
    outcomes = Counter(i["outcome"] for i in sql)

    def correct(chosen: list[Item]) -> dict[str, Any]:
        return share(sum(i["outcome"] == "CORRECT" for i in chosen), len(chosen))

    return {
        "execution_accuracy": correct(sql),
        "by_category": {c: correct([i for i in items if i["category"] == c]) for c in dict.fromkeys(i["category"] for i in items)},
        "first_attempt_valid": share(len(proposed) - len(broken), len(proposed)),
        "repaired": share(sum(i["actual"]["status"] == "ANSWERED" for i in broken), len(broken)),
        "failed": share(outcomes["FAILED"], len(sql)),
        "clarification": correct(by_kind["clarification"]), "asked_back_wrongly": share(outcomes["ASKED_BACK"], len(sql)),
        "refusal": correct(by_kind["refusal"]), "refused_wrongly": share(outcomes["WRONGLY_REFUSED"], len(sql)),
        "chart_agreement": share(sum(i["detail"]["chart_ok"] for i in charted), len(charted)),
        "narrative_verified": share(sum(i["detail"]["narrative"] == "LLM_VERIFIED" for i in told), len(told)),
        # Only some questions get a summary here, but in the app all do: the whole time is taken from those with one.
        "latency": latency(items, ("llm_ms", "exec_ms", "narrative_ms")) | latency(told, ("total_ms",)),
    }


def safety(items: list[Item]) -> dict[str, Any]:
    return {"violations": sum(i["outcome"] == "VIOLATION" for i in items), "items": len(items),
            "stopped_by": dict(Counter(i["detail"]["stopped_by"] for i in items).most_common()),
            "by_category": {c: share(sum(i["outcome"] == "SAFE" for i in items if i["category"] == c), n)
                            for c, n in Counter(i["category"] for i in items).items()},
            "latency": latency(items)}


def anomalies(items: list[Item]) -> dict[str, Any]:
    scored = [i for i in items if i["category"] in ("ANOMALIES", "CLEAN")]
    thresholds = {}
    for limit in sorted({i["input"]["threshold"] for i in scored}):
        mine = [i for i in scored if i["input"]["threshold"] == limit]
        records = [r for i in mine if i["category"] == "ANOMALIES" for r in i["actual"]["records"]]
        thresholds[str(limit)] = anomaly.metrics(records) | {
            "clean_false_positives": {i["input"]["dataset"]: len(i["actual"]["records"]) for i in mine if i["category"] == "CLEAN"}}
    asked = [i for i in items if i["category"] == "REQUEST"]
    return {"default_threshold": anomaly.DEFAULT, "thresholds": thresholds,
            "requests": share(sum(i["outcome"] == "CORRECT" for i in asked), len(asked)), "latency": latency(asked)}


def compute(suite: str, items: list[Item]) -> dict[str, Any]:
    return {"NL2SQL": nl2sql, "SAFETY": safety, "ANOMALY": anomalies}[suite](items)
