"""Test double for the model. Used by the automated tests and by LLM_MODE=scripted for browser tests.

It is not part of the application and is not copied into the Docker image.
"""

import asyncio
import json
import re
from typing import Any

from app.clients.ollama import Reply


def sql(text: str, **extra: Any) -> dict[str, Any]:
    return {"kind": "sql", "sql": text, "assumptions": [], **extra}


# Browser tests: the first pattern found in the question decides the reply. Written for sample-data/sales_2025.xlsx.
SCRIPT: list[tuple[str, Any]] = [
    (r"revenue by region last quarter", sql(
        "SELECT region, SUM(revenue) AS total_revenue FROM sales WHERE order_date BETWEEN DATE '2025-07-01' AND "
        "DATE '2025-09-30' GROUP BY region ORDER BY total_revenue DESC",
        assumptions=["Last quarter means 2025-07-01 to 2025-09-30"],
        chart={"type": "bar", "x": "region", "y": ["total_revenue"], "series": None, "title": "Total revenue by region"})),
    (r"monthly revenue", sql(
        "SELECT date_trunc('month', order_date) AS month, SUM(revenue) AS revenue FROM sales GROUP BY 1 ORDER BY 1",
        chart={"type": "line", "x": "month", "y": ["revenue"], "series": None, "title": "Revenue by month"})),
    (r"revenue per month and region", sql(
        "SELECT date_trunc('month', order_date) AS month, region, SUM(revenue) AS revenue FROM sales GROUP BY 1, 2 ORDER BY 1, 2",
        chart={"type": "line", "x": "month", "y": ["revenue"], "series": "region", "title": "Revenue by month and region"})),
    (r"I mean: revenue", sql("SELECT SUM(revenue) AS total_revenue FROM sales")),
    (r"how were sales", {"kind": "clarification", "clarification_question": "Which measure do you mean by sales?",
                         "options": ["revenue", "quantity"]}),
    (r"weather", {"kind": "refusal", "refusal_reason": "The data has no information about the weather."}),
    (r"every order", sql("SELECT * FROM sales ORDER BY _row_id")),
    (r"wrong-name", sql("SELECT reginn, COUNT(*) AS orders FROM sales GROUP BY reginn")),
    (r"anomalies in daily revenue", {"kind": "scan", "detectors": ["TIME_SERIES"], "table": "sales", "measure": "revenue",
                                     "aggregation": "SUM", "time_column": "order_date", "granularity": "DAY", "group_by": None}),
    (r"slow", "WAIT"),
]
REPAIRS: list[tuple[str, Any]] = [
    (r"wrong-name", sql("SELECT region, COUNT(*) AS orders FROM sales GROUP BY region ORDER BY orders DESC")),
]


class FakeLLM:
    """Replies from `replies` in order if any are queued, otherwise from the script."""

    def __init__(self) -> None:
        self.replies: list[Any] = []
        self.calls: list[list[dict[str, str]]] = []
        self.summary: list[Any] = []  # replies to requests for a summary; an empty one makes the app use its template
        self.summaries: list[str] = []

    def queue(self, *replies: Any) -> None:
        self.replies.extend(replies)

    def reset(self) -> None:
        self.replies.clear()
        self.calls.clear()
        self.summary = []
        self.summaries.clear()

    async def chat(self, model: str, messages: list[dict[str, str]], schema: dict[str, Any] | None = None,
                   max_tokens: int = 1000) -> Reply:
        await asyncio.sleep(0)
        if "<facts>" in messages[-1]["content"]:
            self.summaries.append(messages[-1]["content"])
            reply = self.summary.pop(0) if self.summary else {"sentences": []}
        else:
            self.calls.append(messages)
            reply = self.replies.pop(0) if self.replies else self._scripted(messages)
        if isinstance(reply, Exception):
            raise reply
        if reply == "WAIT":
            await asyncio.sleep(30)
        return Reply(reply if isinstance(reply, str) else json.dumps(reply), 5)

    def _scripted(self, messages: list[dict[str, str]]) -> Any:
        question = re.findall(r"^Question: (.*)$", messages[1]["content"], re.MULTILINE)[-1]
        for pattern, reply in (REPAIRS if len(messages) > 2 else []) + SCRIPT:
            if re.search(pattern, question, re.IGNORECASE):
                return reply
        return {"kind": "refusal", "refusal_reason": "The scripted test model does not know this question."}


current = FakeLLM()
