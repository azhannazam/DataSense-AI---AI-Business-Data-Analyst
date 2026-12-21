"""Versioned prompt files. The file name is the prompt version stored with every answer."""

from functools import lru_cache
from pathlib import Path

NL2SQL = "nl2sql_v8"
NARRATIVE = "narrative_v3"
ANOMALY_PARAMS = "anomaly_params_v2"


@lru_cache
def load(version: str) -> str:
    return (Path(__file__).parent / f"{version}.md").read_text(encoding="utf-8").strip()
