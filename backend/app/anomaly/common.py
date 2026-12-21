"""Shared parts of the detectors: the finding, the thresholds and robust statistics."""

from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
import pandas as pd

Severity = Literal["LOW", "MEDIUM", "HIGH"]
Values = np.ndarray[Any, np.dtype[np.float64]]
MAX_ROW_IDS = 100
TO_Z = 0.6745  # makes MAD comparable to a standard deviation for normal data


@dataclass(frozen=True)
class Thresholds:
    mad: float = 3.5
    iqr: float = 3.0
    time_series: float = 3.5
    min_points: int = 20
    rare_share: float = 0.005


@dataclass
class Finding:
    detector: str
    method: str
    column: str | None
    score: float
    severity: Severity
    explanation: str
    group: dict[str, str] | None = None
    row_ids: list[int] = field(default_factory=list)
    affected: int = 0
    start: str | None = None
    end: str | None = None
    observed: float | None = None
    low: float | None = None
    high: float | None = None
    context: dict[str, Any] = field(default_factory=dict)


@dataclass
class Report:
    """Findings of one detector on one column, and remarks. `skipped` says why nothing could be checked: no findings
    then does not mean that everything is in order. `partly` names the parts left out of a check that did run."""

    findings: list[Finding] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    skipped: str | None = None
    partly: list[str] = field(default_factory=list)


def some(names: list[str], most: int = 3) -> str:
    """The first few names, then how many more."""
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def severity(score: float) -> Severity:
    strength = abs(score)
    return "HIGH" if strength >= 8 else "MEDIUM" if strength >= 5 else "LOW"


def mad(values: Values) -> float:
    return float(np.median(np.abs(values - np.median(values)))) if len(values) else 0.0


def present(values: pd.Series) -> pd.Series:
    """Finite numbers only, as floats."""
    numbers = pd.to_numeric(values, errors="coerce").astype("float64")
    return numbers[np.isfinite(numbers)]


def show(value: float | None, unit: str | None = None) -> str:
    """Numbers as a person would write them: 1,234.50, 12.5%, 0.0031."""
    if value is None:
        return "unknown"
    if unit == "%":
        return f"{value * 100:,.1f}%"
    size = abs(value)
    if float(value).is_integer() and size < 1e15:
        text = f"{value:,.0f}"
    elif size >= 0.1:
        text = f"{value:,.2f}"
    else:
        text = f"{value:.3g}"
    return f"{text} {unit}" if unit else text


def show_outside(value: float, low: float, high: float, unit: str | None = None) -> tuple[str, str, str]:
    """A value just outside its range must not read as one of the limits ("9.1%, above 4.5% to 9.1%")."""
    texts = show(value, unit), show(low, unit), show(high, unit)
    if texts[0] not in texts[1:]:
        return texts
    if unit == "%":
        a, b, c = (f"{v * 100:.3f}%" for v in (value, low, high))
    else:
        a, b, c = (f"{v:,.5g}" + (f" {unit}" if unit else "") for v in (value, low, high))
    return a, b, c


def title(column: str) -> str:
    text = column.replace("_", " ").strip()
    return text[:1].upper() + text[1:]
