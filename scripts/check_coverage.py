"""Check coverage against the targets of the specification (AC-22). Usage: check_coverage.py [coverage.json]"""

import json
import sys
from pathlib import Path

OVERALL = 80.0
TARGETS = {
    "app/nl2sql/guard.py": 95.0,
    "app/importer/types.py": 90.0,
    "app/charts/": 90.0,
    "app/narrative/": 90.0,
    "app/anomaly/detectors/": 90.0,
}


def share(summaries: list[dict]) -> float:
    total = sum(s["num_statements"] for s in summaries)
    return 100 * sum(s["covered_lines"] for s in summaries) / total if total else 0.0


def main() -> int:
    report = json.loads(Path(sys.argv[1] if len(sys.argv) > 1 else "coverage.json").read_text("utf-8"))
    files = {name.replace("\\", "/"): data["summary"] for name, data in report["files"].items()}
    results = [("overall", share(list(files.values())), OVERALL)]
    for part, target in TARGETS.items():
        mine = [s for name, s in files.items() if part in name]
        if not mine:
            print(f"MISSING  {part} is not in the report")
            return 1
        results.append((part, share(mine), target))
    for name, value, target in results:
        print(f"{'ok' if value >= target else 'BELOW':8} {value:5.1f}%  (target {target:.0f}%)  {name}")
    return int(any(value < target for _, value, target in results))


if __name__ == "__main__":
    sys.exit(main())
