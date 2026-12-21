"""Pure detectors: Pandas in, findings out. None of them reads files, databases or the model."""

from app.anomaly.detectors.numeric import group_outliers, numeric_outliers
from app.anomaly.detectors.quality import (
           duplicate_rows,
           impossible_dates,
           invalid_values,
           missing_spikes,
           rare_categories,
)
from app.anomaly.detectors.rows import multivariate
from app.anomaly.detectors.timeseries import time_series

__all__ = ["duplicate_rows", "group_outliers", "impossible_dates", "invalid_values", "missing_spikes", "multivariate", "numeric_outliers",
           "rare_categories", "time_series"]
