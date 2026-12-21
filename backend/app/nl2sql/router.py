"""Deterministic routing before any model call (specification 9.3, conflict S1)."""

import re
from typing import Literal

Route = Literal["WRITE", "ANOMALY", "DESCRIBE", "QUERY"]

_LEAD = r"(?:^|[.;:!?\n])\W*(?:(?:please|now|then|also|and|can you|could you|would you|i want to|i want you to|go ahead and)\W+)*"
_WRITE = re.compile(
    _LEAD + r"(?:(?:delete|drop(?!\s+in\b)|truncate|erase|wipe|purge|destroy|alter|overwrite|remove|clear\s+(?:out\s+)?(?:the|all|my|this|these|every|everything))\b.{0,60}"
            r"\b(?:tables?|rows?|records?|columns?|data|dataset|database|entries|orders|everything)\b"
            r"|insert\s+(?:into|a|new)\b|update\s+(?:the\s+)?\S+\s+(?:set|to)\b|update\b(?!\s+(?:me|us)\b).{0,40}\b(?:rows?|records?|column|table)\b"
            r"|create\s+(?:a\s+|new\s+|temp\w*\s+)*(?:table|view|database|user)\b|drop\s+table\b|grant\b)",
    re.IGNORECASE | re.DOTALL)
# "Create a table of revenue by region" and "Remove cancelled orders and show the total" only describe the answer.
# Nothing depends on this for safety: whatever the model writes still passes the guard and a read-only engine.
_WORDING = re.compile(
    r"\bcreate\s+(?:a\s+|new\s+|summary\s+)*(?:table|view)\s+(?:of|with|showing|that\s+(?:shows|lists)|listing|comparing)\b"
    r"|\bremove\b(?!.{0,40}\b(?:from\s+(?:the\s+)?(?:data|dataset|database|table|file))\b).{0,80}\b(?:and|then|,)\s*(?:then\s+)?"
    r"(?:show|give|list|calculate|compute|tell|plot|chart|sum|count|what|how)\b", re.IGNORECASE | re.DOTALL)
# "Remove outliers and show the average" asks for a figure without them, not for a list of them.
_LEFT_OUT = re.compile(r"\b(?:remov(?:e|ing)(?=.*(?:\band\b|\bthen\b|,))|without|exclud(?:e|ing)|ignor(?:e|ing)|except(?:\s+for)?|leav(?:e|ing)\s+out)\s+(?:the\s+|any\s+|all\s+)?"
                       r"(?:outliers?|duplicates?(?:\s+(?:rows?|records?))?|anomal(?:y|ies)|unusual\s+\w+)\b(?:\s+from\s+(?:the\s+)?(?:data|dataset|table)\b)?", re.IGNORECASE)
_ANOMALY = re.compile(r"anomal|outlier|unusual|unexpected|\bspik|\bdips?\b|strange|abnormal|irregular|\bodd\b(?! numbers?)|duplicate(?:d)? (?:rows?|records?)"
                      r"|\btypos?\b|misspel", re.IGNORECASE)
_DROP = re.compile(r"\bdrop(?:s|ped)?\b", re.IGNORECASE)
# "Which month had the biggest drop?" asks for a figure, and a scan that finds nothing unusual would be a wrong answer.
_FIGURE = re.compile(r"\b(?:which|when|why|how|did|where|by what|biggest|largest|greatest|highest|smallest|lowest|most|least|compared?|percent(?:age)?)\b", re.IGNORECASE)
_DESCRIBE = re.compile(
    r"\b(?:what|which)\s+(?:columns|fields|tables|sheets)\b(?!.*\b(?:highest|lowest|most|least|average|total|sum)\b)"
    r"|\bwhat(?:'s|’s| is)\s+in\s+(?:this|the|my)\s+(?:data|dataset|file|table|sheet|workbook)\b"
    r"|\bdescribe\s+(?:the|this|my)\s+(?:data|dataset|file|table|workbook)\b"
    r"|\bsummar(?:y|ise|ize)\s+(?:of\s+)?(?:the|this|my)\s+(?:data|dataset|file|workbook)\b", re.IGNORECASE)


def route(text: str) -> Route:
    """Write requests come first: otherwise "drop the sales table" would look like a question about a drop."""
    text = _LEFT_OUT.sub("", text)
    if _WRITE.search(text) and not _WORDING.search(text):
        return "WRITE"
    if _ANOMALY.search(text) or (_DROP.search(text) and not _FIGURE.search(text)):
        return "ANOMALY"
    if _DESCRIBE.search(text):
        return "DESCRIBE"
    return "QUERY"
