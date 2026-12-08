from pathlib import Path
import os
from dotenv import load_dotenv
import psycopg
from psycopg.rows import dict_row

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = Path(__file__).resolve().parents[2]
load_dotenv(ROOT_DIR / ".env")
load_dotenv(BACKEND_DIR / ".env")

_CACHED_DSN: str | None = None


def _normalize_dsn(raw_url: str) -> str:
    if raw_url.startswith("postgresql+psycopg://"):
        return "postgresql://" + raw_url[len("postgresql+psycopg://"):]
    return raw_url


def _candidate_dsns() -> list[str]:
    dsns: list[str] = []
    for key in ("SUPABASE_POOLER_URL", "DATABASE_URL"):
        val = os.getenv(key, "").strip()
        if val:
            norm = _normalize_dsn(val)
            if norm not in dsns:
                dsns.append(norm)
    return dsns


def get_db_connection() -> psycopg.Connection:
    """Open a PostgreSQL connection using the configured Supabase DSN."""
    global _CACHED_DSN
    if _CACHED_DSN:
        try:
            return psycopg.connect(_CACHED_DSN, row_factory=dict_row, connect_timeout=10)
        except psycopg.OperationalError:
            _CACHED_DSN = None

    dsns = _candidate_dsns()
    if not dsns:
        raise RuntimeError("DATABASE_URL or SUPABASE_POOLER_URL must be configured in .env")

    last_err: Exception | None = None
    for dsn in dsns:
        try:
            conn = psycopg.connect(dsn, row_factory=dict_row, connect_timeout=10)
            _CACHED_DSN = dsn
            return conn
        except Exception as exc:
            last_err = exc

    raise RuntimeError(f"Could not connect to PostgreSQL database: {last_err}") from last_err
