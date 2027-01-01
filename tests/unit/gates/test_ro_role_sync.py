"""Step R2 関門: PG スキーマと kuebiko_ro 最小権限許可リストの自動整合検証。

pg_schema.py / repo_* に新テーブルを追加して scripts/ensure_ro_role.sh へ書き忘れると、
readonly コンテナで permission denied (HTTP 500) が再発する。
全テーブルを「明示許可リスト」か「明示拒否の内部キャッシュ集合」のどちらかへ必ず分類させる。
"""

from __future__ import annotations

import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_RO_SCRIPT = _REPO_ROOT / "scripts" / "ensure_ro_role.sh"
_STORAGE_DIR = _REPO_ROOT / "src" / "storage"

# readonly インスタンスから意図的に隔離する内部処理専用テーブル (SELECT も禁止)
_RO_DENIED_INTERNAL_TABLES: frozenset[str] = frozenset(
    {
        "detect_bundles",
        "event_pair_cache",
        "event_pair_probe",
        "geo_rescue_decision_cache",
        "org_identity_cache",
        "triage_decision_cache",
    }
)

# 拒否テーブルを参照してもよい full 専用モジュール (readonly では実行されない)
_FULL_ONLY_MODULES: frozenset[str] = frozenset(
    {
        "src/ui/services/maintenance.py",
    }
)

_CREATE_TABLE_RE = re.compile(r"CREATE TABLE IF NOT EXISTS\s+([a-z0-9_]+)", re.IGNORECASE)
_ALLOW_BLOCK_RE = re.compile(r"allow_tables\s+TEXT\[\]\s*:=\s*ARRAY\[(.*?)\];", re.DOTALL)


def _schema_tables() -> set[str]:
    tables: set[str] = set()
    for p in sorted(_STORAGE_DIR.rglob("*.py")):
        for m in _CREATE_TABLE_RE.finditer(p.read_text(encoding="utf-8")):
            tables.add(m.group(1).lower())
    return tables


def _ro_allowed_tables() -> set[str]:
    text = _RO_SCRIPT.read_text(encoding="utf-8")
    m = _ALLOW_BLOCK_RE.search(text)
    assert m is not None, "scripts/ensure_ro_role.sh に allow_tables 配列が見つかりません"
    return {t.lower() for t in re.findall(r"'([a-z0-9_]+)'", m.group(1))}


def test_every_schema_table_is_classified_for_kuebiko_ro() -> None:
    """全スキーマ表が ensure_ro_role.sh 許可リストまたは明示拒否リストに分類されていること。"""
    schema = _schema_tables()
    allowed = _ro_allowed_tables()

    unclassified = sorted(schema - allowed - _RO_DENIED_INTERNAL_TABLES)
    assert not unclassified, (
        "新規テーブルが kuebiko_ro の権限分類から漏れています。"
        "scripts/ensure_ro_role.sh の allow_tables に追加するか、"
        "readonly 非公開の内部キャッシュなら _RO_DENIED_INTERNAL_TABLES へ明示してください: "
        f"{unclassified}"
    )

    overlap = sorted(allowed & _RO_DENIED_INTERNAL_TABLES)
    assert not overlap, f"許可リストと明示拒否リストが重複しています: {overlap}"


def test_ro_denied_tables_are_not_queried_by_readonly_surface() -> None:
    """明示拒否した内部キャッシュ表を UI/検索/公開エクスポート層が参照していないこと。"""
    violations: list[str] = []
    for root_rel in ("src/ui", "src/export", "src/search"):
        root = _REPO_ROOT / root_rel
        for p in sorted(root.rglob("*.py")):
            rel = p.relative_to(_REPO_ROOT).as_posix()
            if rel in _FULL_ONLY_MODULES:
                continue
            txt = p.read_text(encoding="utf-8")
            for tbl in sorted(_RO_DENIED_INTERNAL_TABLES):
                if re.search(rf"\b{re.escape(tbl)}\b", txt):
                    violations.append(f"{rel} -> {tbl}")
    assert not violations, (
        "kuebiko_ro 非許可テーブルが readonly 到達可能コードから参照されています: "
        + ", ".join(violations)
    )


def test_ensure_ro_role_enforces_least_privilege() -> None:
    """ensure_ro_role.sh が全表付与や access_audit 以外の書込権限を許さないこと。"""
    non_comment = "\n".join(
        line
        for line in _RO_SCRIPT.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith(("#", "--"))
    )
    upper = non_comment.upper()
    assert not re.search(r"\bGRANT\b[^\n;]*\bALL\s+TABLES\b", upper)
    assert "ALTER DEFAULT PRIVILEGES" not in upper
    for bad_priv in ("GRANT UPDATE", "GRANT DELETE", "GRANT TRUNCATE", "GRANT ALL"):
        assert bad_priv not in upper, f"禁止された過剰権限が含まれています: {bad_priv}"
    inserts = re.findall(r"GRANT\s+INSERT\s+ON\s+TABLE\s+([^\s;]+)", upper)
    assert inserts and all("ACCESS_AUDIT" in target for target in inserts), (
        f"INSERT 権限は access_audit に限定してください: {inserts}"
    )
