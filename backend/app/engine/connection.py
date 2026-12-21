"""How a dataset file is opened: read-only, no external access, resources capped, configuration locked.

This module is also loaded by the query process, so it must not import the application's configuration.
"""

import re

import duckdb

OUT_OF_MEMORY = "The query needs too much memory. Aggregate or filter the data first."


def open_readonly(path: str, memory_limit: str, threads: int) -> duckdb.DuckDBPyConnection:
    """Settings are passed at connect time because DuckDB shares one instance per file within a process:
    issuing SET on a second connection would fail once the first has locked the configuration."""
    return duckdb.connect(path, read_only=True, config={
        "enable_external_access": "false",
        "autoinstall_known_extensions": "false",
        "autoload_known_extensions": "false",
        "allow_community_extensions": "false",
        "memory_limit": memory_limit,
        "threads": str(threads),
        "temp_directory": "",  # never spill to disk
        "python_enable_replacements": "false",  # no lookup of Python variables by name
        "lock_configuration": "true",
    })


def sanitise(error: Exception) -> str:
    """First line only, no paths, and no echo of the query."""
    text = str(error).split("\n\n")[0].split("\nLINE")[0].replace("\n", " ")
    text = re.sub(r"(?:[A-Za-z]:)?(?:[\\/][^\s\\/'\":]+){2,}", "<path>", text)
    return text[:300]
