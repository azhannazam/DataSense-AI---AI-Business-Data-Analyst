"""Column statistics and semantic roles, computed with Pandas from the converted values."""

import re
from typing import Any

import numpy as np
import pandas as pd

from app.importer.types import to_text
from app.models import dumps

ID_NAME = re.compile(r"(^|_)(id|ids|code|number|no|ref|key|uuid|guid|sku)(_|$)")
BINS = 20


def semantic_role(values: pd.Series, data_type: str, name: str, distinct: int) -> str:
    rows = int(values.notna().sum())
    if data_type in ("DATE", "DATETIME"):
        return "TIME"
    share = distinct / rows if rows else 0
    if data_type in ("TEXT", "INTEGER") and ID_NAME.search(name) and share >= 0.5 and rows >= 2:
        return "IDENTIFIER"
    if data_type == "INTEGER":
        # Unique whole numbers are an identifier only when they simply count up (1, 2, 3, …).
        steps = values.dropna().astype("int64").diff().dropna()
        return "IDENTIFIER" if rows >= 20 and share >= 0.95 and len(steps) and (steps == 1).mean() >= 0.95 else "MEASURE"
    if data_type == "DECIMAL":
        return "MEASURE"
    if data_type == "BOOLEAN":
        return "DIMENSION"
    long_text = rows > 0 and values.dropna().head(1000).str.len().mean() > 40
    if share >= 0.95 and rows >= 20 and not long_text:
        return "IDENTIFIER"
    return "DIMENSION" if distinct <= max(50, 0.05 * rows) and not long_text else "TEXT"


def _histogram(values: pd.Series, is_time: bool) -> list[dict[str, Any]]:
    numbers = values.astype("int64") if is_time else values.astype("float64")
    if numbers.empty or numbers.min() == numbers.max():
        return []
    counts, edges = np.histogram(numbers, bins=min(BINS, max(1, numbers.nunique())))

    def label(edge: float) -> Any:
        return to_text(pd.Timestamp(int(edge), unit="us").to_pydatetime())[:10] if is_time else float(edge)  # type: ignore[index]

    return [{"from": label(edges[i]), "to": label(edges[i + 1]), "count": int(n)} for i, n in enumerate(counts)]


def _value(value: Any, data_type: str) -> Any:
    if data_type in ("DATE", "DATETIME"):
        return to_text(pd.Timestamp(value).to_pydatetime())
    if data_type == "BOOLEAN":
        return bool(value)
    if data_type == "INTEGER":
        return int(value)
    if data_type == "DECIMAL":
        return float(value)
    return str(value)


def profile(values: pd.Series, data_type: str, name: str) -> dict[str, Any]:
    """Values for the statistics columns of `dataset_columns`."""
    present = values.dropna()
    counts = present.value_counts()
    distinct = len(counts)
    out: dict[str, Any] = {
        "null_count": int(values.isna().sum()), "distinct_count": distinct,
        "semantic_role": semantic_role(values, data_type, name, distinct),
        "min_value": None, "max_value": None, "mean": None, "median": None, "stddev": None, "histogram_json": None,
    }
    # Ties are broken by value so that profiles are reproducible.
    top = sorted(((v, int(n)) for v, n in counts.head(200).items()), key=lambda p: (-p[1], str(p[0])))[:20]
    out["top_values_json"] = dumps([{"value": _value(v, data_type), "count": n} for v, n in top])
    out["sample_values_json"] = dumps([_value(v, data_type) for v in present.drop_duplicates().head(5)])
    if distinct and data_type != "BOOLEAN":
        out["min_value"] = str(_value(present.min(), data_type))[:200]
        out["max_value"] = str(_value(present.max(), data_type))[:200]
    if distinct and data_type in ("INTEGER", "DECIMAL"):
        numbers = present.astype("float64")
        out["mean"], out["median"] = float(numbers.mean()), float(numbers.median())
        out["stddev"] = float(numbers.std()) if len(numbers) > 1 else 0.0
    if distinct and data_type in ("INTEGER", "DECIMAL", "DATE", "DATETIME"):
        out["histogram_json"] = dumps(_histogram(present, data_type in ("DATE", "DATETIME")))
    return out
