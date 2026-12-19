"""既定の DB の場所（db.py）を検証する。"""

from System.db import default_db_path


def test_uses_legacy_db_only_when_current_is_missing(tmp_path):
    current, legacy = tmp_path / "web.db", tmp_path / "legacy.db"
    assert default_db_path(current, legacy) == current  # どちらも無ければ新しい場所に作る
    legacy.touch()
    assert default_db_path(current, legacy) == legacy  # 移行前の DB だけなら使い続ける
    current.touch()
    assert default_db_path(current, legacy) == current
