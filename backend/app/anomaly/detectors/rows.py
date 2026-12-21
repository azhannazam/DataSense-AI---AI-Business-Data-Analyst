"""MULTIVARIATE: rows whose combination of measures is unusual (Isolation Forest, optional)."""

from typing import Any

import numpy as np
import pandas as pd

from app.anomaly.common import TO_Z, Finding, Report, Thresholds, mad, show, title

SHARE = 0.005


def multivariate(table: pd.DataFrame, t: Thresholds) -> Report:
    """`table` holds the measures only. The forest is seeded, so the same data gives the same findings."""
    data = table.apply(pd.to_numeric, errors="coerce").astype("float64").replace([np.inf, -np.inf], np.nan)
    data = data.loc[:, data.nunique() > 2].dropna()
    if data.shape[1] < 2 or len(data) < max(t.min_points, 50):
        return Report(skipped="unusual combinations need at least 50 rows and two measures with several values")
    from sklearn.ensemble import IsolationForest  # slow to import and rarely needed

    forest = IsolationForest(n_estimators=100, random_state=42, n_jobs=1).fit(data.to_numpy())
    strangeness = pd.Series(-forest.score_samples(data.to_numpy()), index=data.index)
    count = max(1, int(SHARE * len(data)))
    top = strangeness.sort_values(ascending=False, kind="stable").head(count)
    z = pd.DataFrame({c: TO_Z * (data[c] - data[c].median()) / (mad(data[c].to_numpy()) or data[c].std() or 1.0) for c in data})
    report = Report()
    row: Any
    for row, score in top.items():
        if score < 0.6:  # 0.5 is an average row; the top 0.5% of ordinary data is not unusual
            break
        first, second = z.loc[row].abs().sort_values(ascending=False).index[:2]
        report.findings.append(Finding(
            "MULTIVARIATE", "Isolation Forest over all measures", None, float(score), "HIGH" if score >= 0.75 else "LOW",
            f"Source row {row} combines unusual values: {title(first).lower()} {show(float(data.loc[row, first]))} and "
            f"{title(second).lower()} {show(float(data.loc[row, second]))}.", None, [int(row)], 1))
    return report
