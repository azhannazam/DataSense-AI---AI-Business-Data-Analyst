"""Process configuration from environment variables and .env."""

import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    host: str = "127.0.0.1"
    frontend_port: int = 3000
    backend_port: int = 8000
    data_dir: Path = Path("./data")
    evaluation_dir: Path = Path("./evaluation")  # questions, files and planted anomalies
    log_level: str = "INFO"

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5-coder:7b"
    llm_timeout_seconds: float = 300
    llm_max_concurrency: int = 1
    llm_mode: Literal["ollama", "scripted"] = "ollama"

    query_engine: Literal["duckdb"] = "duckdb"
    query_timeout_seconds: float = 15
    query_memory_limit: str = "1GB"
    query_threads: int = 2
    max_result_rows: int = 10_000

    max_upload_mb: int = 50
    max_rows_per_table: int = 1_000_000
    max_columns_per_table: int = 200
    max_sheets: int = 20

    session_secret: str = ""
    session_idle_hours: float = 12
    cookie_secure: bool = False

    @property
    def data_path(self) -> Path:
        path = self.data_dir if self.data_dir.is_absolute() else ROOT / self.data_dir
        return path.resolve()

    @property
    def evaluation_path(self) -> Path:
        path = self.evaluation_dir if self.evaluation_dir.is_absolute() else ROOT / self.evaluation_dir
        return path.resolve()

    @property
    def db_path(self) -> Path:
        return self.data_path / "app.db"

    @property
    def ollama_url(self) -> str:
        """`localhost` resolves to IPv6 first on Windows and costs seconds per request; Ollama listens on IPv4."""
        return self.ollama_base_url.rstrip("/").replace("//localhost", "//127.0.0.1")

    def dataset_dir(self, dataset_id: int) -> Path:
        return self.data_path / "datasets" / str(dataset_id)

    def secret(self) -> str:
        """The signing secret: from the environment, or generated once into the data directory."""
        if self.session_secret:
            return self.session_secret
        path = self.data_path / "secret.key"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(secrets.token_urlsafe(48), encoding="utf-8")
            path.chmod(0o600)
        return path.read_text(encoding="utf-8").strip()


@lru_cache
def get_config() -> Config:
    return Config()
