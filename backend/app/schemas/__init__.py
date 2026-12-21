"""Request models. Responses are plain dictionaries built by the serialisers in app/services."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Username = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9_.-]{3,40}$")]
Password = Annotated[str, StringConstraints(min_length=10, max_length=200)]
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", max_length=60)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
Role = Literal["admin", "analyst"]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AdminSetup(Body):
    username: Username
    display_name: Name
    password: Password


class Login(Body):
    username: Annotated[str, StringConstraints(max_length=100)]
    password: Annotated[str, StringConstraints(max_length=200)]


class PasswordChange(Body):
    current_password: Annotated[str, StringConstraints(max_length=200)]
    new_password: Password


class UserCreate(Body):
    username: Username
    display_name: Name
    password: Password
    role: Role = "analyst"


class UserPatch(Body):
    display_name: Name | None = None
    password: Password | None = None
    role: Role | None = None
    is_active: bool | None = None


class DatasetPatch(Body):
    name: Name | None = None
    description: Note | None = None
    visibility: Literal["PRIVATE", "ALL"] | None = None


DataType = Literal["INTEGER", "DECIMAL", "TEXT", "DATE", "DATETIME", "BOOLEAN"]
DateOrder = Literal["DMY", "MDY"]


class ColumnOverride(Body):
    """Keyed by column ordinal, which stays stable when a header row change renames columns."""

    data_type: DataType | None = None
    date_order: DateOrder | None = None
    excluded: bool | None = None


class TableOverride(Body):
    header_row: int | None = Field(default=None, ge=0, le=1_000_000, description="1-based; 0 means no header row")
    columns: dict[int, ColumnOverride] = {}
    excluded: bool = False


class ImportOptions(Body):
    encoding: Annotated[str, StringConstraints(max_length=40)] | None = None
    delimiter: Literal[",", ";", "\t", "|"] | None = None
    date_order: DateOrder | None = None
    decimal_style: Literal["POINT", "COMMA"] | None = None
    tables: dict[Annotated[str, StringConstraints(max_length=255)], TableOverride] = {}


class TablePatch(Body):
    description: Note | None = None


class ColumnPatch(Body):
    description: Note | None = None
    semantic_role: Literal["MEASURE", "DIMENSION", "TIME", "IDENTIFIER", "TEXT"] | None = None


class SettingsPatch(BaseModel):
    """Checked against RuntimeSettings, which owns the bounds."""

    model_config = ConfigDict(extra="allow")

    def changes(self) -> dict[str, Any]:
        return dict(self.model_extra or {})


class SessionCreate(Body):
    title: Name | None = None


class SessionPatch(Body):
    title: Name


class QuestionCreate(Body):
    text: Annotated[str, StringConstraints(max_length=1000)]
    clarification_of: int | None = Field(default=None, description="The question this text clarifies")


class ScanRequest(Body):
    """Names are checked against the dataset by `app.anomaly.request`."""

    detectors: list[Annotated[str, StringConstraints(max_length=40)]] = Field(default=[], max_length=8)
    table: Annotated[str, StringConstraints(max_length=100)] | None = None
    measure: Annotated[str, StringConstraints(max_length=100)] | None = None
    aggregation: Literal["SUM", "AVG", "COUNT", "MIN", "MAX"] | None = None
    time_column: Annotated[str, StringConstraints(max_length=100)] | None = None
    granularity: Literal["DAY", "WEEK", "MONTH", "AUTO"] | None = None
    group_by: Annotated[str, StringConstraints(max_length=100)] | None = None


class StatusNote(Body):
    note: Note | None = None


class PinCreate(Body):
    question_id: int
    title: Name | None = None


class PinPatch(Body):
    title: Name | None = None
    position: Annotated[int, Field(ge=0, le=1000)] | None = None


class Rating(Body):
    """Thumbs up or down. 0 takes the rating back."""

    rating: Literal[-1, 0, 1]
    comment: Note | None = None


class EvaluationStart(Body):
    suite: Literal["NL2SQL", "ANOMALY", "SAFETY"]


class EditedSql(Body):
    sql: Annotated[str, StringConstraints(min_length=1, max_length=20_000)]


class ChartChoice(Body):
    type: Literal["bar", "hbar", "grouped_bar", "stacked_bar", "line", "area", "scatter", "histogram", "kpi", "none"]
    x: Annotated[str, StringConstraints(max_length=200)] | None = None
    y: list[Annotated[str, StringConstraints(max_length=200)]] = Field(default=[], max_length=10)
    series: Annotated[str, StringConstraints(max_length=200)] | None = None
