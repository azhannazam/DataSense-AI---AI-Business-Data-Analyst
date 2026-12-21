"""What generated SQL may contain. Everything not listed here is rejected.

Two sets, because sqlglot parses well-known functions into their own node types and leaves the rest
as `Anonymous` with a name. Both are allow-lists: file, HTTP, system, extension, random and
string-repeating functions are absent, so they are refused without being named anywhere.
"""

from sqlglot import exp

AGGREGATES: frozenset[type[exp.Expression]] = frozenset({
    exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max, exp.Median, exp.Stddev, exp.StddevPop, exp.StddevSamp,
    exp.Variance, exp.VariancePop, exp.PercentileCont, exp.PercentileDisc, exp.ApproxDistinct, exp.ApproxQuantile,
    exp.Corr, exp.CovarPop, exp.CovarSamp, exp.First, exp.Last, exp.AnyValue, exp.ArgMax, exp.ArgMin, exp.GroupConcat,
    exp.CountIf, exp.LogicalAnd, exp.LogicalOr,
})
NAMED_AGGREGATES = frozenset({"mean", "mode", "product", "regr_slope", "regr_intercept", "regr_r2", "skewness", "kurtosis"})

FUNCTIONS: frozenset[type[exp.Expression]] = AGGREGATES | {
    # window
    exp.RowNumber, exp.Rank, exp.DenseRank, exp.PercentRank, exp.CumeDist, exp.Ntile, exp.Lag, exp.Lead,
    exp.FirstValue, exp.LastValue, exp.NthValue,
    # math
    exp.Abs, exp.Ceil, exp.Floor, exp.Round, exp.Sign, exp.Sqrt, exp.Pow, exp.Exp, exp.Ln, exp.Log, exp.Mod,
    exp.Greatest, exp.Least, exp.IsNan, exp.IsInf, exp.Pi,
    # string
    exp.Lower, exp.Upper, exp.Trim, exp.Length, exp.Substring, exp.Left, exp.Right, exp.Replace, exp.Concat,
    exp.ConcatWs, exp.Contains, exp.StartsWith, exp.EndsWith, exp.StrPosition, exp.SplitPart, exp.RegexpLike,
    exp.RegexpReplace, exp.RegexpExtract, exp.RegexpFullMatch, exp.Reverse,
    # conditional and cast
    exp.Coalesce, exp.Nullif, exp.If, exp.Case, exp.Cast, exp.TryCast,
    # date and time
    exp.TimestampTrunc, exp.DateTrunc, exp.Extract, exp.Year, exp.Month, exp.Day, exp.Quarter, exp.Week, exp.WeekOfYear,
    exp.DayOfWeek, exp.DayOfWeekIso, exp.DayOfYear, exp.Hour, exp.Minute, exp.Second, exp.TimeToUnix, exp.Monthname,
    exp.LastDay, exp.DateDiff, exp.DateAdd, exp.DateSub, exp.TimeToStr, exp.StrToTime, exp.DateFromParts, exp.ToDays,
    exp.CurrentDate, exp.CurrentTimestamp, exp.Date,
}
NAMED_FUNCTIONS = NAMED_AGGREGATES | {
    "trunc", "isfinite", "prefix", "suffix", "date_part", "datepart", "isoyear", "dow", "dayname", "date_sub", "datesub",
    "try_strptime", "to_months", "to_years", "to_weeks", "to_hours", "to_minutes", "to_seconds", "now", "today", "age",
}

# Grammar that is neither a function nor a statement.
SYNTAX: frozenset[type[exp.Expression]] = frozenset({
    exp.Select, exp.Union, exp.Intersect, exp.Except, exp.Subquery, exp.With, exp.CTE, exp.From, exp.Join, exp.Table,
    exp.TableAlias, exp.Alias, exp.Column, exp.Identifier, exp.Star, exp.Literal, exp.Boolean, exp.Null, exp.Var,
    exp.Where, exp.Group, exp.Having, exp.Qualify, exp.Order, exp.Ordered, exp.Limit, exp.Offset, exp.Distinct,
    exp.Window, exp.WindowSpec, exp.Filter, exp.WithinGroup, exp.IgnoreNulls, exp.RespectNulls, exp.Paren, exp.Tuple,
    exp.Rollup, exp.Cube, exp.GroupingSets, exp.Escape,
    exp.And, exp.Or, exp.Not, exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.NullSafeEQ, exp.NullSafeNEQ,
    exp.Is, exp.In, exp.Between, exp.Like, exp.ILike, exp.Exists, exp.Any, exp.All,
    exp.Add, exp.Sub, exp.Mul, exp.Div, exp.IntDiv, exp.Neg, exp.DPipe, exp.Interval, exp.IntervalSpan, exp.DataType,
    exp.DataTypeParam,
})

_T = exp.DataType.Type
CAST_TYPES = frozenset({
    _T.BOOLEAN, _T.TINYINT, _T.SMALLINT, _T.INT, _T.BIGINT, _T.INT128, _T.FLOAT, _T.DOUBLE, _T.DECIMAL, _T.VARCHAR,
    _T.TEXT, _T.CHAR, _T.DATE, _T.TIME, _T.TIMESTAMP, _T.TIMESTAMPNTZ, _T.DATETIME, _T.INTERVAL,
})
