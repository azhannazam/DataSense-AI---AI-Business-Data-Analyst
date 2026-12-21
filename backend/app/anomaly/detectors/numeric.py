"""NUMERIC_OUTLIER and GROUP_OUTLIER: single values far from the middle of their column or group."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from app.anomaly.common import (
    TO_Z,
    Finding,
    Report,
    Thresholds,
    Values,
    mad,
    present,
    severity,
    show_outside,
    some,
    title,
)

HEAVY = 0.05  # above this share the tail is the distribution, not an anomaly
FAR = 3.5  # what counts as the tail. Fixed: with the user's threshold, a stricter one would switch columns on
MAX_GROUPS = 30
MIN_EXPLAINED = 0.05


@dataclass
class Scores:
    z: pd.Series
    low: float
    high: float
    limit: float  # flagged when |z| is above this
    method: str


def _needs_log(raw: Values) -> bool:
    """Right-skewed positive values are judged on a log scale. The skew must come from the bulk of the data and
    not from the very outliers that are being looked for, so the log has to make the middle 80% more symmetric."""
    if not len(raw) or raw.min() < 0 or raw.max() == raw.min() or not pd.Series(raw).skew() > 2:  # type: ignore[operator]
        return False

    def lopsided(x: Values) -> float:
        low, middle, high = np.percentile(x, [10, 50, 90])
        return float(abs(high + low - 2 * middle) / (high - low)) if high > low else 1.0

    return lopsided(np.log1p(raw)) < lopsided(raw)


def robust_scores(values: pd.Series, t: Thresholds) -> Scores | None:
    """Modified z-scores. None when the values have no spread to measure against."""
    raw: Values = values.to_numpy(dtype=float)
    logged = _needs_log(raw)
    x = np.log1p(raw) if logged else raw
    middle, spread = float(np.median(x)), mad(x)
    note = " on a log scale" if logged else ""
    if spread > 0:
        z, limit = TO_Z * (x - middle) / spread, t.mad
        reach = t.mad * spread / TO_Z
        low, high = middle - reach, middle + reach
        method = f"Modified z-score{note}: distance from the median in units of the median absolute deviation"
    else:
        q1, q3 = (float(q) for q in np.percentile(x, [25, 75]))
        iqr = q3 - q1
        if iqr <= 0:
            return None
        low, high = q1 - t.iqr * iqr, q3 + t.iqr * iqr
        z, limit = (x - middle) / (iqr / 1.349), 0.0
        z = np.where((x < low) | (x > high), z, 0.0)
        method = f"Quartile fences{note}: more than {t.iqr:g} interquartile ranges outside the middle half"
    if logged:
        low, high = float(np.expm1(low)), float(np.expm1(high))
    if (raw >= 0).mean() >= 0.99:
        low = max(low, 0.0)  # the column is not negative in practice, so neither is its expected range
    return Scores(pd.Series(z, index=values.index), low, high, limit, method)


def _tail(s: Scores) -> float:
    """Share of the values far from the middle, whatever the threshold is set to."""
    return float((s.z.abs() > (FAR if s.limit else 0)).mean())


def _finding(detector: str, column: str, value: float, row: int, s: Scores, unit: str | None,
             group: dict[str, str] | None) -> Finding:
    score = float(s.z.loc[row])
    side = "above" if value > s.high else "below"
    where = f" for {' and '.join(f'{title(k).lower()} {v}' for k, v in group.items())}" if group else ""
    seen, low, high = show_outside(value, s.low, s.high, unit)
    text = (f"{title(column)} in source row {row} is {seen}, {'far ' if abs(score) >= 8 else ''}{side} the expected "
            f"range of {low} to {high}{where}.")
    return Finding(detector, s.method, column, score, severity(score), text, group, [row], 1,
                   observed=value, low=s.low, high=s.high)


def numeric_outliers(values: pd.Series, column: str, t: Thresholds, unit: str | None = None) -> Report:
    """`values` is indexed by source row number."""
    values = present(values)
    if len(values) < t.min_points:
        return Report(skipped=f"{title(column)} has only {len(values)} values; at least {t.min_points} are needed to judge single values")
    if values.nunique() < 3:
        return Report(skipped=f"{title(column)} has fewer than three different values")
    s = robust_scores(values, t)
    if s is None:
        return Report(skipped=f"most values of {title(column).lower()} are the same, so there is no usual spread to compare with")
    flagged = s.z[s.z.abs() > s.limit]
    if (tail := _tail(s)) > HEAVY:
        return Report(skipped="too many values lie far from the middle", notes=[f"{title(column)}: {tail:.0%} of the values lie far from the median. The "
                             "distribution is heavy-tailed, so outlier detection is not meaningful for this column."])
    order = flagged.abs().sort_values(ascending=False, kind="stable").index
    return Report([_finding("NUMERIC_OUTLIER", column, float(values.loc[r]), int(r), s, unit, None) for r in order])


def explains(values: pd.Series, groups: pd.Series) -> float:
    """Share of the differences in rank between rows that the grouping accounts for (epsilon squared, 0 to 1)."""
    ranks = values.rank()
    sizes, means = ranks.groupby(groups).size(), ranks.groupby(groups).mean()
    n = len(ranks)
    spread = float(((ranks - ranks.mean()) ** 2).sum())
    return float((sizes * (means - ranks.mean()) ** 2).sum()) / spread if n > 1 and spread else 0.0


def group_outliers(values: pd.Series, groups: pd.Series, column: str, by: str, t: Thresholds, unit: str | None = None,
                   exclude: set[int] | None = None, always: bool = False) -> Report:
    """Values that are ordinary for the column but not for their own group. `exclude`: rows already flagged globally.

    A grouping that has nothing to do with the values (who approved an invoice) only repeats the column-wide
    check with less data, so it is skipped unless the user asked for it (`always`).
    """
    values = present(values)
    groups = groups.loc[values.index].dropna().astype(str)
    values = values.loc[groups.index]
    names = groups.value_counts()
    if not 2 <= len(names) <= MAX_GROUPS:
        return Report(skipped=f"{title(by)} has {len(names)} values; groups can be compared for 2 to {MAX_GROUPS}")
    if not always and explains(values, groups) < MIN_EXPLAINED:
        return Report()  # nothing to find that the column-wide check does not see
    report = Report(skipped=f"the groups of {title(by).lower()} are too small or their values too alike")
    left_out: list[str] = []
    for name in names.index:
        mine = values[groups == name]
        s = robust_scores(mine, t) if len(mine) >= t.min_points and mine.nunique() >= 3 else None
        if s is None:
            left_out.append(str(name))
            continue
        flagged = s.z[s.z.abs() > s.limit]
        report.skipped = None
        if _tail(s) > HEAVY:
            report.notes.append(f"{title(column)} within {title(by).lower()} {name} is heavy-tailed, so it was not checked for outliers.")
            report.partly.append(f"{title(by).lower()} {name}, where too many values lie far from the middle")
            continue
        report.findings += [_finding("GROUP_OUTLIER", column, float(mine.loc[r]), int(r), s, unit, {by: str(name)})
                            for r in flagged.index if int(r) not in (exclude or set())]
    if left_out and report.skipped is None:
        report.partly.append(f"{title(by).lower()} {some(left_out)}, with too few values of {title(column).lower()} or values too alike")
    report.findings.sort(key=lambda f: -abs(f.score))
    return report
