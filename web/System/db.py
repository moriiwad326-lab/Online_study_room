"""SQLite の接続を作る共通の入口（auth.py / materials.py が同じ DB ファイルを使う）。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "data" / "onsta.db"
# web/ に分ける前の置き場所（リポジトリ直下の System/data/）。git 管理外なので git pull では移らない
LEGACY_DB_PATH = Path(__file__).resolve().parents[2] / "System" / "data" / "onsta.db"


def default_db_path(current: Path = DB_PATH, legacy: Path = LEGACY_DB_PATH) -> Path:
    """既定の DB。以前の場所にだけ DB があれば、空の DB を作らずにそれを使い続ける。"""
    if not current.exists() and legacy.exists():
        return legacy
    return current


DEFAULT_DB_PATH = default_db_path()


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn
