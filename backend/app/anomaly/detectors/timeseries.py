"""TIME_SERIES: periods whose total or average departs from the periods around them."""

import itertools
from typing import Any, Literal

import numpy as np
import pandas as pd
from scipy.stats import theilslopes

from app.anomaly.common import TO_Z, Finding, Report, Thresholds, Values, mad, severity, show_outside, title

Granularity = Literal["DAY", "WEEK", "MONTH"]
Aggregation = Literal["SUM", "AVG", "COUNT", "MIN", "MAX"]
FREQUENCY = {"DAY": "D", "WEEK": "W-SUN", "MONTH": "M"}
WINDOW = {"DAY": 28, "WEEK": 8, "MONTH": 6}  # neighbouring periods that form the baseline
MIN_PERIODS = 12
NAMES = {"DAY": "daily", "WEEK": "weekly", "MONTH": "monthly"}
WORDS = {"SUM": "Total", "AVG": "Average", "COUNT": "Number of", "MIN": "Lowest", "MAX": "Highest"}


def choose_granularity(times: pd.Series) -> Granularity | None:
    """Daily with at least 60 days and at most 30% gaps, else weekly, else monthly. None: too short for any."""
    times = times.dropna()
    if len(times) >= 200:  # one date typed wrongly must not stretch the calendar by years
        times = times[times.between(times.quantile(0.002), times.quantile(0.998))]
    days = pd.Series(times.dt.normalize().unique())
    if days.empty:
        return None
    span = (days.max() - days.min()).days + 1
    if len(days) >= 60 and 1 - len(days) / span <= 0.3:
        return "DAY"
    for option in ("WEEK", "MONTH"):
        periods = days.dt.to_period(FREQUENCY[option])
        full = (periods.max() - periods.min()).n + 1
        if periods.nunique() >= MIN_PERIODS and 1 - periods.nunique() / full <= 0.3:
            return option  # type: ignore[return-value]
    return None


def aggregate(times: pd.Series, values: pd.Series | None, how: Aggregation, granularity: Granularity) -> pd.Series:
    """One value per period, without half-finished periods at either end. A period without any row counts as 0 if such
    periods hardly ever lack rows: no orders on a working day is a finding, no orders on Sundays is not."""
    known = times.notna() if values is None else times.notna() & values.notna()
    moments = times[known]
    periods = moments.dt.to_period(FREQUENCY[granularity])
    numbers = pd.Series(1.0, index=moments.index) if values is None else values[known].astype("float64")
    method = {"SUM": "sum", "AVG": "mean", "COUNT": "count", "MIN": "min", "MAX": "max"}[how]
    out: pd.Series = numbers.groupby(periods).agg(method).sort_index()
    if how in ("SUM", "COUNT") and granularity != "DAY" and len(out) > 3:
        out = out[~_incomplete(moments, periods)]
    if how in ("SUM", "COUNT") and len(out) >= MIN_PERIODS:
        out = _with_gaps(out, set(times.dropna().dt.to_period(FREQUENCY[granularity])), granularity)
    return out


def _with_gaps(series: pd.Series, present: set[pd.Period], granularity: Granularity) -> pd.Series:
    every = pd.period_range(series.index[0], series.index[-1], freq=FREQUENCY[granularity])
    if len(every) == len(series) or len(every) > 2 * len(series):
        return series
    slots = pd.Series([p.dayofweek if granularity == "DAY" else 0 for p in every], index=every)
    regular = pd.Series([p in present for p in every], index=every).groupby(slots).transform("mean") >= 0.9
    absent = [p for p, usual in zip(every, regular, strict=True) if usual and p not in present]
    if not absent:
        return series
    zeros = pd.Series(0.0, index=pd.PeriodIndex(absent, freq=FREQUENCY[granularity]))
    out: pd.Series = pd.concat([series, zeros]).sort_index()  # type: ignore[list-item]
    return out


def _incomplete(moments: pd.Series, periods: pd.Series) -> Any:
    """First or last period whose data starts later, or stops earlier, than is usual for a period."""
    days = moments.dt.normalize()
    begins = periods.dt.start_time.dt.normalize()
    offsets = (days - begins).dt.days.groupby(periods)
    first, last = offsets.min().sort_index(), offsets.max().sort_index()
    slack = 1 if str(periods.dt.freq.freqstr).startswith("W") else 4
    out = np.zeros(len(first), dtype=bool)
    out[0] = first.iloc[0] > first.iloc[1:-1].median() + slack
    out[-1] = last.iloc[-1] < last.iloc[1:-1].median() - slack
    return out


def _trend(y: Values) -> Values:
    """A robust straight line, so that steady growth is not mistaken for anomalies at both ends."""
    x = np.arange(len(y), dtype=float)
    at = np.unique(np.linspace(0, len(y) - 1, min(len(y), 400)).astype(int))
    slope, intercept, _, _ = theilslopes(y[at], x[at])
    return np.asarray(intercept + slope * x, dtype=float)


def _nearest(index: int, pool: Any, count: int) -> Any:
    """Positions in `pool` closest to `index`, without `index` itself."""
    others = pool[pool != index]
    return others[np.argsort(np.abs(others - index), kind="stable")[:count]]


def baseline(series: pd.Series, granularity: Granularity, t: Thresholds) -> pd.DataFrame | None:
    """value, expected, low, high and z for each period. None when there is nothing to measure against."""
    y: Values = series.to_numpy(dtype=float)
    n, window = len(y), WINDOW[granularity]
    if n < MIN_PERIODS:
        return None
    trend = _trend(y)
    flat = y - trend
    places = np.arange(n)
    weekday = np.array([p.dayofweek for p in series.index]) if granularity == "DAY" else None
    weekly = weekday is not None and n >= 14 and min(np.bincount(weekday, minlength=7)[np.unique(weekday)]) >= 3
    expected = np.empty(n)
    for i in range(n):
        if weekly and weekday is not None:
            near = _nearest(i, places[weekday == weekday[i]], max(4, window // 7))
        else:
            near = _nearest(i, places, window)
        expected[i] = np.median(flat[near])
    residual = flat - expected
    overall = mad(residual)
    scale = np.array([mad(residual[_nearest(i, places, max(window, 12))]) for i in range(n)])
    # The local spread adapts to noisy stretches; the overall one stops a quiet stretch from raising alarms.
    scale = np.maximum(scale, overall)
    scale = np.maximum(scale, 0.005 * float(np.median(np.abs(y))))
    if not (scale > 0).all():
        return None
    reach = t.time_series * scale / TO_Z
    center = expected + trend
    low = center - reach
    if (y >= 0).all():
        low = np.maximum(low, 0.0)
    return pd.DataFrame({"value": y, "expected": center, "low": low, "high": center + reach,
                         "z": TO_Z * residual / scale}, index=series.index)


def compare(times: pd.Series, values: pd.Series | None, how: Aggregation, step: Granularity, t: Thresholds,
            exclude: set[int] | None = None) -> pd.DataFrame | None:
    """The baseline of a series. One to three odd rows in a period are left out when it is judged, because they are
    reported on their own; when most of a period is odd, the period itself is the finding."""
    series = aggregate(times, values, how, step)
    ordinary = series
    if exclude and values is not None:
        odd = pd.Series(values.index.isin(exclude), index=values.index)
        per_period = odd.groupby(times.dt.to_period(FREQUENCY[step])).transform("sum")
        size = odd.groupby(times.dt.to_period(FREQUENCY[step])).transform("size")
        kept = ~(odd & (per_period <= 3) & (per_period < 0.5 * size))
        ordinary = aggregate(times[kept], values[kept], how, step)
    frame = baseline(ordinary, step, t)
    if frame is not None:
        frame["value"] = series.reindex(frame.index)
    return frame


def time_series(times: pd.Series, values: pd.Series | None, column: str, t: Thresholds, *, how: Aggregation = "SUM",
                granularity: Granularity | None = None, time_column: str = "", unit: str | None = None,
                group: dict[str, str] | None = None, exclude: set[int] | None = None) -> Report:
    """`values` None counts rows. `column` names the measure in the findings. Rows in `exclude` are already
    reported as single outliers: a period that stands out only because of them is not reported again."""
    times = pd.to_datetime(times)
    step = granularity or choose_granularity(times)
    short = f"at least {MIN_PERIODS} days, weeks or months with few gaps are needed to judge {title(column).lower()} over time"
    if step is None:
        return Report(skipped=short)
    frame = compare(times, values, how, step, t, exclude)
    if frame is None:
        return Report(skipped=short if len(aggregate(times, values, how, step)) < MIN_PERIODS else
                      f"{title(column).lower()} is the same in most periods, so there is no usual spread to compare with")
    flagged = frame[frame.z.abs() > t.time_series]
    if len(flagged) > 0.1 * len(frame) and len(flagged) > 3:
        return Report(skipped="it changes too irregularly", notes=[f"{title(column)} changes too irregularly from period to period for {NAMES[step]} anomaly detection."])
    weekly = " of the same weekday" if step == "DAY" else ""
    method = f"Robust {NAMES[step]} baseline: {how.lower()} per {step.lower()} against the median of nearby periods{weekly}"
    subject = "Number of rows" if values is None else f"{WORDS[how]} {title(column).lower()}"
    where = f" for {' and '.join(f'{title(k).lower()} {v}' for k, v in group.items())}" if group else ""
    report = Report(partly=_left_out(times, values, how, step, frame.index))
    row: Any
    period: Any
    for period, row in flagged.iterrows():
        when = label(period, step)
        side = "above" if row.z > 0 else "below"
        seen, low, high = show_outside(float(row.value), float(row.low), float(row.high), unit)
        text = (f"{subject}{where} {when} was {seen}, {'well ' if abs(row.z) >= 5 else ''}{side} the expected "
                f"range of {low} to {high} for that period.")
        report.findings.append(Finding(
            "TIME_SERIES", method, column, float(row.z), severity(row.z), text, group, [], 0,
            str(period.start_time.date()), str(period.end_time.date()), float(row.value), float(row.low), float(row.high),
            {"aggregation": how, "granularity": step, "time_column": time_column, "without_single_rows": bool(exclude)}))
    report.findings.sort(key=lambda f: -abs(f.score))
    return report


def _left_out(times: pd.Series, values: pd.Series | None, how: Aggregation, step: Granularity, judged: Any) -> list[str]:
    """What the comparison did not look at: half periods at the ends, long stretches without rows, rows without a date."""
    known = times.notna() if values is None else times.notna() & values.notna()
    periods = times[known].dt.to_period(FREQUENCY[step])
    out = []
    ends = sorted({periods.min(), periods.max()} - set(judged))
    if ends and how in ("SUM", "COUNT"):
        out.append(f"{NAMES[step]} figures {' and '.join(label(p, step) for p in ends)}, because the data covers only part of that time")
    last = pd.Series(judged)
    gaps = [(a, b) for a, b in itertools.pairwise(last) if (b - a).n - 1 >= (7 if step == "DAY" else 2)]
    out += [f"the time from {(a + 1).start_time.date()} to {(b - 1).end_time.date()}, which has no rows" for a, b in gaps[:3]]
    if undated := int(times.isna().sum() if values is None else (times.isna() & values.notna()).sum()):
        out.append(f"{undated:,} {'row' if undated == 1 else 'rows'} without a date in the comparison of periods")
    return out


def label(period: pd.Period, step: str) -> str:
    if step == "DAY":
        return f"on {period.start_time.date()}"
    if step == "WEEK":
        return f"in the week of {period.start_time.date()}"
    return f"in {period.start_time:%Y-%m}"
