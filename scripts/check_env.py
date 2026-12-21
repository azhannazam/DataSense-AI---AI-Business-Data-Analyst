"""Check that this computer can run DataSense AI. Changes nothing. Exit code 1 when something required is missing."""

import importlib.util
import json
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
failed = False


def report(ok: bool, text: str, fix: str = "", required: bool = True) -> None:
    global failed
    failed |= required and not ok
    print(f"[{'ok' if ok else 'MISSING' if required else 'note'}] {text}" + (f"\n          {fix}" if fix and not ok else ""))


def version(command: str) -> str | None:
    path = shutil.which(command)
    if not path:
        return None
    done = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=30, check=False)
    return done.stdout.strip() or None


def main() -> int:
    report(sys.version_info >= (3, 11), f"Python {sys.version.split()[0]}", "Install Python 3.11 or newer.")
    node = version("node")
    report(bool(node) and int((node or "v0").lstrip("v").split(".")[0]) >= 22, f"Node.js {node or 'not found'}",
           "Install Node.js 22 or newer. Docker users do not need it.")
    packages = all(importlib.util.find_spec(p) for p in ("fastapi", "duckdb", "sqlglot", "scipy", "sklearn"))
    report(packages, "Backend packages", 'Run: pip install -e "backend[dev]" with the Python of backend/.venv')
    report((ROOT / "frontend/node_modules").is_dir(), "Frontend packages", "Run: npm ci in the frontend folder")
    free = shutil.disk_usage(ROOT).free / 1024**3
    report(free > 3, f"{free:.0f} GB of free disk space", "Keep at least 3 GB free for datasets and results.", required=False)
    if packages:
        sys.path.insert(0, str(ROOT / "backend"))
        from app.config import get_config

        cfg = get_config()
        try:
            with urllib.request.urlopen(f"{cfg.ollama_url}/api/tags", timeout=5) as reply:
                models = [m["name"] for m in json.load(reply)["models"]]
        except (OSError, ValueError, KeyError):
            report(False, f"Ollama at {cfg.ollama_base_url}", "Start Ollama. Without it everything except questions works.", required=False)
        else:
            wanted = {cfg.ollama_model, f"{cfg.ollama_model}:latest"}
            report(True, f"Ollama at {cfg.ollama_base_url}")
            report(bool(wanted & set(models)), f"Model {cfg.ollama_model}", f"Run: ollama pull {cfg.ollama_model}", required=False)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
