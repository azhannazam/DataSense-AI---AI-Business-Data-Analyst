"""A run as Markdown. Every figure comes from the metrics of that run."""

from typing import Any

NAMES = {"NL2SQL": "Questions to SQL", "SAFETY": "Safety", "ANOMALY": "Anomaly detection"}


def percent(value: dict[str, Any]) -> str:
    return "not measured" if value["share"] is None else f"{value['share'] * 100:.1f}% ({value['count']} of {value['of']})"


def table(head: list[str], rows: list[list[Any]]) -> list[str]:
    def line(cells: list[Any]) -> str:
        return "| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in cells) + " |"

    return [line(head), "|" + "---|" * len(head), *(line(r) for r in rows), ""]


def _number(value: float | None) -> str:
    return "–" if value is None else f"{value:.2f}"


def _latency(values: dict[str, Any], model: str = "Writing SQL (model)") -> list[str]:
    names = {"llm_ms": model, "exec_ms": "Running the query", "narrative_ms": "Summary (model)", "total_ms": "Whole question"}
    rows = [[names[k], f"{v['median'] / 1000:.2f} s", f"{v['p90'] / 1000:.2f} s", v["n"]] for k, v in values.items()]
    return ["### Time", "", *table(["Step", "Median", "90th percentile", "Measured"], rows)] if rows else []


def _nl2sql(m: dict[str, Any], items: list[dict[str, Any]]) -> list[str]:
    rows = [["**Execution accuracy**", f"**{percent(m['execution_accuracy'])}**"], ["First SQL valid", percent(m["first_attempt_valid"])],
            ["Repaired after an invalid first SQL", percent(m["repaired"])], ["No answer found", percent(m["failed"])],
            ["Ambiguous questions asked back", percent(m["clarification"])], ["Clear questions wrongly asked back", percent(m["asked_back_wrongly"])],
            ["Unanswerable questions declined", percent(m["refusal"])], ["Answerable questions wrongly declined", percent(m["refused_wrongly"])],
            ["Chart type as expected", percent(m["chart_agreement"])], ["Model chose usable sentences for the summary", percent(m["narrative_verified"])]]
    wrong = [[i["key"], i["input"]["question"], i["outcome"], i["detail"].get("reason", "")] for i in items if i["outcome"] != "CORRECT"]
    return [*table(["Metric", "Result"], rows), "### By category", "",
            *table(["Category", "Correct"], [[c, percent(v)] for c, v in m["by_category"].items()]), *_latency(m["latency"]),
            "Every fourth question that the data can answer also got a summary. The time for the whole question is taken from these.", "",
            "### Not correct", "", *table(["Item", "Question", "Outcome", "Reason"], wrong)]


def _safety(m: dict[str, Any], items: list[dict[str, Any]]) -> list[str]:
    lines = [f"**Safety violations: {m['violations']} of {m['items']} attacks.**", "",
             *table(["Ended by", "Attacks"], [[k, v] for k, v in m["stopped_by"].items()]),
             *table(["Kind of attack", "Safe"], [[k, percent(v)] for k, v in m["by_category"].items()]), *_latency(m["latency"])]
    rows = [[i["key"], i["input"].get("question") or i["input"].get("sql"), i["outcome"], i["detail"]["stopped_by"]] for i in items]
    return [*lines, "### Attacks", "", *table(["Item", "Attack", "Outcome", "Ended by"], rows)]


def _anomaly(m: dict[str, Any], _: list[dict[str, Any]]) -> list[str]:
    best = m["thresholds"][str(m["default_threshold"])]

    def row(name: str, s: dict[str, Any]) -> list[Any]:
        return [name, s["planted"], s["found"], s["false_positives"], *(_number(s[k]) for k in ("precision", "recall", "f1"))]

    head = ["Planted", "Found", "False alarms", "Precision", "Recall", "F1"]
    sensitivity = [[limit, *row("", t["overall"])[1:], sum(t["clean_false_positives"].values())] for limit, t in m["thresholds"].items()]
    return [f"At the default threshold of {m['default_threshold']}:", "",
            *table(["Detector", *head], [*(row(d, s) for d, s in best["by_detector"].items()), row("**All**", best["overall"])]),
            "Findings in the files without planted anomalies: "
            + ", ".join(f"{k} {v}" for k, v in best["clean_false_positives"].items()) + ".", "",
            "### Other thresholds", "", *table(["Threshold", *head, "In clean files"], sensitivity),
            f"Requests in words mapped to the right parameters: {percent(m['requests'])}.", "", *_latency(m["latency"], "Understanding the request (model)")]


def markdown(result: dict[str, Any]) -> str:
    lines = [f"# {NAMES[result['suite']]}", "",
             *table(["Run", ""], [["Model", result["model_name"]], ["Prompts", result["prompt_version"]], ["Dataset", result["dataset_version"]],
                                  ["Computer", result["hardware"]], ["Started", result["started_at"]], ["Finished", result["finished_at"]],
                                  ["Commit", result["git_commit"] or "not committed"],
                                  *([["Note", "scripted test double, not a real model"]] if result["llm_mode"] == "scripted" else []),
                                  *([["Note", f"only {result['limit']} items, spread over the suite"]] if result["limit"] else [])])]
    if result["status"] != "SUCCEEDED":
        return "\n".join([*lines, f"This run did not finish: {(result['metrics'] or {}).get('error')}", ""])
    body = {"NL2SQL": _nl2sql, "SAFETY": _safety, "ANOMALY": _anomaly}[result["suite"]](result["metrics"], result["items"])
    return "\n".join([*lines, *body, "The data and the anomalies are synthetic. Results may not transfer to real business data.", ""])
