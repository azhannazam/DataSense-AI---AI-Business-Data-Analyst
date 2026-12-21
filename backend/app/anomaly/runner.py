"""Runs detectors over the tables of one dataset. No metadata database, no HTTP and no model in here."""

import hashlib
import logging
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

import pandas as pd

from app.anomaly import detectors
from app.anomaly.common import Finding, Report, Thresholds, some
from app.anomaly.detectors.numeric import MAX_GROUPS
from app.anomaly.detectors.timeseries import Aggregation, Granularity
from app.engine.duckdb_engine import engine, quoted

log = logging.getLogger("datasense")
Detector = Literal["NUMERIC_OUTLIER", "TIME_SERIES", "GROUP_OUTLIER", "DUPLICATE_ROW", "RARE_CATEGORY", "MISSING_SPIKE",
                   "INVALID_VALUE", "MULTIVARIATE"]
STANDARD: tuple[Detector, ...] = ("NUMERIC_OUTLIER", "TIME_SERIES", "GROUP_OUTLIER", "DUPLICATE_ROW", "RARE_CATEGORY",
                                  "MISSING_SPIKE", "INVALID_VALUE")
MAX_PER_COLUMN = 50
MAX_REASONS = 5  # why something was not checked
PERIODS = "periods of "  # prefix of a date column without its impossible dates; no imported column can contain spaces
RATE = re.compile(r"(^|_)(rate|price|pct|percent|percentage|ratio|share|avg|average|mean|median|score|age|discount|margin_pct|temperature)(_|$)")
NUMBER, TIME = ("INTEGER", "DECIMAL"), ("DATE", "DATETIME")


@dataclass(frozen=True)
class Col:
    name: str
    type: str
    role: str
    unit: str | None = None


@dataclass(frozen=True)
class Source:
    name: str
    columns: tuple[Col, ...]

    def find(self, name: str | None) -> Col | None:
        return next((c for c in self.columns if c.name == name), None)

    def having(self, role: str) -> list[Col]:
        return [c for c in self.columns if c.role == role]

    @property
    def measures(self) -> list[Col]:
        return [c for c in self.having("MEASURE") if c.type in NUMBER]

    @property
    def time(self) -> Col | None:
        return next(iter(self.having("TIME")), None)


@dataclass
class Scan:
    """What to look for. Empty fields mean "everything suitable"."""

    detectors: tuple[Detector, ...] = STANDARD
    table: str | None = None
    measure: str | None = None
    aggregation: Aggregation | None = None
    time_column: str | None = None
    granularity: Granularity | None = None
    group_by: str | None = None


@dataclass
class Located:
    table: str
    finding: Finding

    @property
    def key(self) -> str:
        """Stable across runs: detector, table, column, group, and period or rows."""
        f = self.finding
        place = f"{f.start}:{f.end}" if f.detector in ("TIME_SERIES", "MISSING_SPIKE") else ",".join(map(str, f.row_ids))
        if f.detector == "RARE_CATEGORY":
            place = str(f.context.get("value"))
        if f.detector == "DUPLICATE_ROW" and f.affected > len(f.row_ids):
            place = "summary"
        extra = {k: v for k, v in f.context.items() if k in ("aggregation", "granularity", "time_column")}
        text = repr((f.detector, self.table, f.column, sorted((f.group or {}).items()), place, sorted(extra.items())))
        return hashlib.sha256(text.encode()).hexdigest()[:32]


@dataclass
class Outcome:
    found: list[Located] = field(default_factory=list)
    notes: list[dict[str, str | None]] = field(default_factory=list)
    omitted: int = 0
    most: int = MAX_PER_COLUMN
    checks: int = 0  # detectors that had something to judge
    skipped: list[str] = field(default_factory=list)

    def add(self, table: str, report: Report) -> None:
        """Volume control: the strongest findings per detector and column, the rest only counted."""
        self.found += [Located(table, f) for f in report.findings[:self.most]]
        self.omitted += max(0, len(report.findings) - self.most)
        self.notes += [{"table": table, "text": n} for n in report.notes]
        self.checks += report.skipped is None
        self.skipped += [s for s in dict.fromkeys([*([report.skipped] if report.skipped else []), *report.partly]) if s not in self.skipped]


def load(path: Path, table: str, columns: Sequence[Col], where: str = "") -> pd.DataFrame:
    """Columns as detectors want them: numbers as floats, labels as categories, indexed by source row."""
    parts = ["_row_id"]
    for c in columns:
        name = quoted(c.name)
        parts.append(f"CAST({name} AS DOUBLE) AS {name}" if c.type in NUMBER
                     else f"CAST({name} AS TIMESTAMP) AS {name}" if c.type in TIME
                     else f"CAST({name} AS VARCHAR) AS {name}")
    data = engine.internal(path, f"SELECT {', '.join(parts)} FROM {quoted(table)} {where} ORDER BY _row_id", timeout=120)
    frame: pd.DataFrame = data.to_pandas(strings_to_categorical=True)
    return frame.set_index("_row_id")


def moments(data: pd.DataFrame, time: Col) -> pd.Series:
    name = PERIODS + time.name
    return data[name if name in data else time.name]


def default_aggregation(measure: Col) -> Aggregation:
    return "AVG" if measure.unit == "%" or RATE.search(measure.name) else "SUM"


def run(path: Path, sources: Sequence[Source], scan: Scan, t: Thresholds,
        progress: Callable[[float], None] = lambda _: None, most: int = MAX_PER_COLUMN) -> Outcome:
    chosen = [s for s in sources if scan.table in (None, s.name)]
    out = Outcome(most=most)
    for i, source in enumerate(chosen):
        needed = _needed(source, scan)
        data = load(path, source.name, needed)
        for c in needed:
            if c.type in TIME and (wrong := detectors.impossible_dates(data[c.name], t)):
                data[PERIODS + c.name] = data[c.name].mask(data.index.isin(wrong))
                if "TIME_SERIES" in scan.detectors:
                    out.notes.append({"table": source.name, "text": f"{len(wrong):,} {'row' if len(wrong) == 1 else 'rows'} with an impossible "
                                      f"{c.name.replace('_', ' ')} {'was' if len(wrong) == 1 else 'were'} left out when periods were compared."})
        steps = list(_steps(source, data, scan, t))
        for j, step in enumerate(steps):
            out.add(source.name, step())
            progress((i + (j + 1) / len(steps)) / len(chosen))
        del data
    out.notes += [{"table": scan.table, "text": f"Not checked: {reason}."} for reason in out.skipped[:MAX_REASONS]]
    if len(out.skipped) > MAX_REASONS:
        out.notes.append({"table": scan.table, "text": f"{len(out.skipped) - MAX_REASONS} more checks were not possible with this data."})
    rank = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    out.found.sort(key=lambda x: (rank[x.finding.severity], -abs(x.finding.score)))
    return out


def _needed(source: Source, scan: Scan) -> list[Col]:
    if {"DUPLICATE_ROW", "RARE_CATEGORY", "MISSING_SPIKE", "INVALID_VALUE", "MULTIVARIATE"} & set(scan.detectors) and not scan.measure:
        return list(source.columns)
    names = {scan.measure, scan.time_column or (source.time.name if source.time else None), scan.group_by}
    if "GROUP_OUTLIER" in scan.detectors and not scan.group_by:
        names |= {c.name for c in source.having("DIMENSION")}
    if {"DUPLICATE_ROW", "MULTIVARIATE"} & set(scan.detectors):
        return list(source.columns)
    return [c for c in source.columns if c.name in names or (scan.measure is None and c in source.measures)]


def _steps(source: Source, data: pd.DataFrame, scan: Scan, t: Thresholds) -> Iterator[Callable[[], Report]]:
    wanted = set(scan.detectors)
    asked = source.find(scan.measure)
    measures = [asked] if asked else source.measures
    numeric = [c for c in measures if c.type in NUMBER]
    time = source.find(scan.time_column) or source.time
    # With a measure chosen, quality checks look at that column only.
    columns = [asked] if asked else list(source.columns)
    # Rows already reported for a column. The detectors below do not report the same cell again.
    flagged: dict[str, set[int]] = {}

    def invalid(c: Col) -> Report:
        report = detectors.invalid_values(data[c.name], c.name, t, unit=c.unit, is_date=c.type in TIME)
        flagged[c.name] = {r for f in report.findings for r in f.row_ids}
        return report

    def outliers(c: Col) -> Report:
        report = detectors.numeric_outliers(data[c.name], c.name, t, c.unit)
        known = flagged.get(c.name, set())
        report.findings = [f for f in report.findings if f.row_ids[0] not in known]
        flagged[c.name] = known | {r for f in report.findings for r in f.row_ids}
        return report

    if "INVALID_VALUE" in wanted:
        for c in columns:
            if c.type in (*NUMBER, *TIME) and c.role != "IDENTIFIER":
                yield lambda c=c: invalid(c)  # type: ignore[misc]
    if "NUMERIC_OUTLIER" in wanted:  # otherwise nothing is left out below: the user would never hear of it
        for c in numeric:
            yield lambda c=c: outliers(c)  # type: ignore[misc]
    if "GROUP_OUTLIER" in wanted:
        grouping = source.find(scan.group_by)
        dimensions = [grouping] if grouping else [c for c in source.having("DIMENSION") if c.name in data and data[c.name].nunique() <= MAX_GROUPS]
        for c in numeric:
            yield lambda c=c: _groups(data, c, dimensions, t, flagged.get(c.name, set()), bool(grouping))  # type: ignore[misc]
    if "TIME_SERIES" in wanted and time:
        counted: list[Col | None] = [None] if scan.aggregation == "COUNT" and not asked else [*numeric]
        for m in counted:
            yield lambda c=m: _series(data, c, time, scan, t, flagged.get(c.name, set()) if c else set())  # type: ignore[misc]
    if "DUPLICATE_ROW" in wanted:
        yield lambda: detectors.duplicate_rows(data[[c for c in data if not str(c).startswith(PERIODS)]])
    if "RARE_CATEGORY" in wanted:
        for c in columns:
            if c.role == "DIMENSION" and c.type == "TEXT":
                yield lambda c=c: detectors.rare_categories(data[c.name], c.name, t)  # type: ignore[misc]
    if "MISSING_SPIKE" in wanted and time:
        for c in columns:
            if c.name != time.name:
                yield lambda c=c: detectors.missing_spikes(data[c.name], moments(data, time), c.name, t, time.name)  # type: ignore[misc]
    if "MULTIVARIATE" in wanted and len(source.measures) >= 2:
        yield lambda: detectors.multivariate(data[[c.name for c in source.measures]], t)


def _groups(data: pd.DataFrame, measure: Col, dimensions: list[Col], t: Thresholds, flagged: set[int],
            always: bool) -> Report:
    """One finding per row: the grouping in which the value stands out most."""
    best: dict[int, Finding] = {}
    notes: list[str] = []
    partly: list[str] = []
    skipped = [] if dimensions else ["no column has few enough different values to form groups"]
    tried = 0
    for d in dimensions:
        if d.name == measure.name:
            continue
        report = detectors.group_outliers(data[measure.name], data[d.name], measure.name, d.name, t, measure.unit, flagged, always)
        notes += report.notes
        partly += report.partly if always else []  # unasked, each row is also judged in other groupings
        tried += 1
        skipped += [report.skipped] if report.skipped else []
        for f in report.findings:
            row = f.row_ids[0]
            if row not in best or abs(f.score) > abs(best[row].score):
                best[row] = f
    return Report(sorted(best.values(), key=lambda f: -abs(f.score)), notes, skipped[0] if len(skipped) >= max(tried, 1) else None, partly)


def _series(data: pd.DataFrame, measure: Col | None, time: Col, scan: Scan, t: Thresholds,
            flagged: set[int]) -> Report:
    how = scan.aggregation or (default_aggregation(measure) if measure else "COUNT")
    values = None if measure is None else data[measure.name]
    name = measure.name if measure else "rows"
    unit = measure.unit if measure and how != "COUNT" else None

    def one(rows: Any, group: dict[str, str] | None) -> Report:
        return detectors.time_series(moments(data, time).loc[rows], None if values is None else values.loc[rows], name, t, how=how,
                                     granularity=scan.granularity, time_column=time.name, unit=unit, group=group,
                                     exclude=flagged)

    if not scan.group_by:
        return one(slice(None), None)
    report, left_out = Report(skipped=""), []
    labels = data[scan.group_by].value_counts().index
    for label in labels[:MAX_GROUPS]:
        part = one(data[scan.group_by] == label, {scan.group_by: str(label)})
        report.findings += part.findings
        report.notes += part.notes
        left_out += [(str(label), part.skipped)] if part.skipped else []
        report.skipped = None if part.skipped is None or report.skipped is None else part.skipped
    by = scan.group_by.replace("_", " ")
    if report.skipped is None:
        for reason in dict.fromkeys(r for _, r in left_out):
            report.partly.append(f"{by} {some([n for n, r in left_out if r == reason])}, because {reason}")
    if len(labels) > MAX_GROUPS:
        report.partly.append(f"all but the {MAX_GROUPS} largest groups of {by}")
    report.findings.sort(key=lambda f: -abs(f.score))
    return report


def as_dict(item: Located) -> dict[str, Any]:
    return {"table": item.table, "key": item.key, **asdict(item.finding)}
