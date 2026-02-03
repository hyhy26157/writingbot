import json
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Optional


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _db_path() -> str:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "writingbot.db")


@contextmanager
def connect() -> Iterable[sqlite3.Connection]:
    conn = sqlite3.connect(_db_path())
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON;")
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS documents (
              id INTEGER PRIMARY KEY,
              title TEXT NOT NULL,
              created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
              document_id INTEGER PRIMARY KEY,
              capture_interval_sec INTEGER NOT NULL DEFAULT 5,
              suggestion_interval_sec INTEGER NOT NULL DEFAULT 300,
              font_size_pt INTEGER NOT NULL DEFAULT 8,
              updated_at TEXT NOT NULL,
              FOREIGN KEY(document_id) REFERENCES documents(id)
            );

            CREATE TABLE IF NOT EXISTS snapshots (
              id INTEGER PRIMARY KEY,
              document_id INTEGER NOT NULL,
              created_at TEXT NOT NULL,
              html TEXT,
              plain_text TEXT,
              ast_json TEXT,
              stats_json TEXT NOT NULL,
              delta_json TEXT,
              prev_snapshot_id INTEGER,
              changed INTEGER NOT NULL,
              compacted INTEGER NOT NULL DEFAULT 0,
              FOREIGN KEY(document_id) REFERENCES documents(id),
              FOREIGN KEY(prev_snapshot_id) REFERENCES snapshots(id)
            );

            CREATE INDEX IF NOT EXISTS idx_snapshots_doc_created
              ON snapshots(document_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_snapshots_doc_id
              ON snapshots(document_id, id);

            CREATE TABLE IF NOT EXISTS compactions (
              id INTEGER PRIMARY KEY,
              document_id INTEGER NOT NULL,
              created_at TEXT NOT NULL,
              start_snapshot_id INTEGER NOT NULL,
              end_snapshot_id INTEGER NOT NULL,
              summary_json TEXT NOT NULL,
              summary_text TEXT NOT NULL,
              FOREIGN KEY(document_id) REFERENCES documents(id)
            );

            CREATE INDEX IF NOT EXISTS idx_compactions_doc_id
              ON compactions(document_id, id);

            CREATE TABLE IF NOT EXISTS insights (
              id INTEGER PRIMARY KEY,
              document_id INTEGER NOT NULL,
              created_at TEXT NOT NULL,
              snapshot_id INTEGER,
              insights_json TEXT NOT NULL,
              FOREIGN KEY(document_id) REFERENCES documents(id),
              FOREIGN KEY(snapshot_id) REFERENCES snapshots(id)
            );
            """
        )

        # Lightweight migrations for existing DBs.
        cols = conn.execute("PRAGMA table_info(settings);").fetchall()
        col_names = {c["name"] for c in cols}
        if "suggestion_interval_sec" not in col_names:
            conn.execute("ALTER TABLE settings ADD COLUMN suggestion_interval_sec INTEGER NOT NULL DEFAULT 300;")

        doc = conn.execute("SELECT id FROM documents LIMIT 1;").fetchone()
        if doc is None:
            conn.execute(
                "INSERT INTO documents (title, created_at) VALUES (?, ?);",
                ("Untitled", _utc_now_iso()),
            )
            document_id = conn.execute("SELECT id FROM documents LIMIT 1;").fetchone()["id"]
            conn.execute(
                "INSERT INTO settings (document_id, capture_interval_sec, suggestion_interval_sec, font_size_pt, updated_at) VALUES (?, ?, ?, ?, ?);",
                (document_id, 5, 300, 8, _utc_now_iso()),
            )
        conn.commit()


@dataclass(frozen=True)
class Document:
    id: int
    title: str
    created_at: str


def get_document(document_id: int = 1) -> Optional[Document]:
    with connect() as conn:
        row = conn.execute(
            "SELECT id, title, created_at FROM documents WHERE id = ?;",
            (document_id,),
        ).fetchone()
        if row is None:
            return None
        return Document(id=row["id"], title=row["title"], created_at=row["created_at"])


def get_settings(document_id: int = 1) -> dict[str, Any]:
    with connect() as conn:
        row = conn.execute(
            "SELECT capture_interval_sec, suggestion_interval_sec, font_size_pt, updated_at FROM settings WHERE document_id = ?;",
            (document_id,),
        ).fetchone()
        if row is None:
            return {
                "capture_interval_sec": 5,
                "suggestion_interval_sec": 300,
                "font_size_pt": 8,
                "updated_at": _utc_now_iso(),
            }
        return dict(row)


def update_settings(
    document_id: int, *, capture_interval_sec: int, suggestion_interval_sec: int, font_size_pt: int
) -> dict[str, Any]:
    capture_interval_sec = max(1, min(int(capture_interval_sec), 3600))
    suggestion_interval_sec = max(5, min(int(suggestion_interval_sec), 86400))
    font_size_pt = max(6, min(int(font_size_pt), 72))
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO settings (document_id, capture_interval_sec, suggestion_interval_sec, font_size_pt, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(document_id) DO UPDATE SET
              capture_interval_sec=excluded.capture_interval_sec,
              suggestion_interval_sec=excluded.suggestion_interval_sec,
              font_size_pt=excluded.font_size_pt,
              updated_at=excluded.updated_at;
            """,
            (document_id, capture_interval_sec, suggestion_interval_sec, font_size_pt, _utc_now_iso()),
        )
        conn.commit()
    return get_settings(document_id)


def latest_snapshot_id(document_id: int) -> Optional[int]:
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM snapshots WHERE document_id = ? ORDER BY id DESC LIMIT 1;",
            (document_id,),
        ).fetchone()
        return None if row is None else int(row["id"])


def get_snapshot_plain_text(snapshot_id: int) -> Optional[str]:
    with connect() as conn:
        row = conn.execute(
            "SELECT plain_text FROM snapshots WHERE id = ?;",
            (snapshot_id,),
        ).fetchone()
        if row is None:
            return None
        return row["plain_text"]


def insert_snapshot(
    *,
    document_id: int,
    html: str,
    plain_text: str,
    ast: dict[str, Any],
    stats: dict[str, Any],
    prev_snapshot_id: Optional[int],
    delta: Optional[dict[str, Any]],
    changed: bool,
) -> int:
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO snapshots
              (document_id, created_at, html, plain_text, ast_json, stats_json, delta_json, prev_snapshot_id, changed, compacted)
            VALUES
              (?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
            """,
            (
                document_id,
                _utc_now_iso(),
                html,
                plain_text,
                json.dumps(ast, ensure_ascii=False),
                json.dumps(stats, ensure_ascii=False),
                None if delta is None else json.dumps(delta, ensure_ascii=False),
                prev_snapshot_id,
                1 if changed else 0,
            ),
        )
        snapshot_id = int(cur.lastrowid)
        conn.commit()
        return snapshot_id


def list_recent_snapshots(document_id: int, *, limit: int = 50) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 500))
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT id, created_at, stats_json, changed, compacted
            FROM snapshots
            WHERE document_id = ?
            ORDER BY id DESC
            LIMIT ?;
            """,
            (document_id, limit),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            out.append(
                {
                    "id": int(r["id"]),
                    "created_at": r["created_at"],
                    "stats": json.loads(r["stats_json"]),
                    "changed": bool(r["changed"]),
                    "compacted": bool(r["compacted"]),
                }
            )
        return out


def list_recent_deltas(document_id: int, *, limit: int = 50) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 500))
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT id, created_at, prev_snapshot_id, delta_json, changed
            FROM snapshots
            WHERE document_id = ? AND compacted = 0 AND prev_snapshot_id IS NOT NULL
            ORDER BY id DESC
            LIMIT ?;
            """,
            (document_id, limit),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            out.append(
                {
                    "snapshot_id": int(r["id"]),
                    "prev_snapshot_id": int(r["prev_snapshot_id"]),
                    "created_at": r["created_at"],
                    "changed": bool(r["changed"]),
                    "delta": json.loads(r["delta_json"]) if r["delta_json"] else None,
                }
            )
        out.reverse()
        return out


def list_deltas_since(document_id: int, *, since_iso: str, limit: int = 500) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 2000))
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT id, created_at, prev_snapshot_id, delta_json, changed
            FROM snapshots
            WHERE document_id = ?
              AND compacted = 0
              AND prev_snapshot_id IS NOT NULL
              AND created_at >= ?
            ORDER BY id ASC
            LIMIT ?;
            """,
            (document_id, since_iso, limit),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            out.append(
                {
                    "snapshot_id": int(r["id"]),
                    "prev_snapshot_id": int(r["prev_snapshot_id"]),
                    "created_at": r["created_at"],
                    "changed": bool(r["changed"]),
                    "delta": json.loads(r["delta_json"]) if r["delta_json"] else None,
                }
            )
        return out


def get_latest_context(document_id: int, *, keep_last: int = 50) -> dict[str, Any]:
    keep_last = max(1, min(int(keep_last), 500))
    with connect() as conn:
        compactions = conn.execute(
            """
            SELECT id, created_at, start_snapshot_id, end_snapshot_id, summary_text, summary_json
            FROM compactions
            WHERE document_id = ?
            ORDER BY id DESC
            LIMIT 5;
            """,
            (document_id,),
        ).fetchall()
        summaries = [
            {
                "id": int(r["id"]),
                "created_at": r["created_at"],
                "start_snapshot_id": int(r["start_snapshot_id"]),
                "end_snapshot_id": int(r["end_snapshot_id"]),
                "summary_text": r["summary_text"],
                "summary": json.loads(r["summary_json"]),
            }
            for r in compactions
        ]

        rows = conn.execute(
            """
            SELECT id, created_at, plain_text, ast_json, stats_json
            FROM snapshots
            WHERE document_id = ? AND compacted = 0
            ORDER BY id DESC
            LIMIT ?;
            """,
            (document_id, keep_last),
        ).fetchall()
        snapshots = []
        for r in rows:
            snapshots.append(
                {
                    "id": int(r["id"]),
                    "created_at": r["created_at"],
                    "plain_text": r["plain_text"] or "",
                    "ast": json.loads(r["ast_json"]) if r["ast_json"] else None,
                    "stats": json.loads(r["stats_json"]),
                }
            )
        snapshots.reverse()
        return {"summaries": summaries, "snapshots": snapshots}



def compact_old_snapshots(document_id: int, *, keep_last: int = 200, max_to_compact: int = 1000) -> Optional[dict[str, Any]]:
    keep_last = max(50, min(int(keep_last), 5000))
    max_to_compact = max(50, min(int(max_to_compact), 10000))

    with connect() as conn:
        ids = conn.execute(
            """
            SELECT id
            FROM snapshots
            WHERE document_id = ? AND compacted = 0
            ORDER BY id ASC;
            """,
            (document_id,),
        ).fetchall()
        if len(ids) <= keep_last:
            return None

        to_compact_count = min(len(ids) - keep_last, max_to_compact)
        to_compact_ids = [int(r["id"]) for r in ids[:to_compact_count]]
        start_id = to_compact_ids[0]
        end_id = to_compact_ids[-1]

        rows = conn.execute(
            """
            SELECT id, created_at, stats_json, changed
            FROM snapshots
            WHERE document_id = ? AND id BETWEEN ? AND ?
            ORDER BY id ASC;
            """,
            (document_id, start_id, end_id),
        ).fetchall()
        if not rows:
            return None

        stats = [json.loads(r["stats_json"]) for r in rows]
        word_counts = [int(s.get("word_count", 0)) for s in stats]
        char_counts = [int(s.get("char_count", 0)) for s in stats]
        changed_count = sum(1 for r in rows if int(r["changed"]) == 1)

        summary = {
            "snapshot_count": len(rows),
            "changed_snapshots": changed_count,
            "word_count_min": min(word_counts) if word_counts else 0,
            "word_count_max": max(word_counts) if word_counts else 0,
            "char_count_min": min(char_counts) if char_counts else 0,
            "char_count_max": max(char_counts) if char_counts else 0,
            "start_created_at": rows[0]["created_at"],
            "end_created_at": rows[-1]["created_at"],
        }
        summary_text = (
            f"Compacted {len(rows)} snapshots ({rows[0]['created_at']} \u2192 {rows[-1]['created_at']}). "
            f"Changed: {changed_count}. Words: {summary['word_count_min']}\u2192{summary['word_count_max']}."
        )

        conn.execute(
            """
            INSERT INTO compactions
              (document_id, created_at, start_snapshot_id, end_snapshot_id, summary_json, summary_text)
            VALUES
              (?, ?, ?, ?, ?, ?);
            """,
            (document_id, _utc_now_iso(), start_id, end_id, json.dumps(summary), summary_text),
        )

        conn.execute(
            """
            UPDATE snapshots
            SET compacted = 1,
                html = NULL,
                plain_text = NULL,
                ast_json = NULL,
                delta_json = NULL
            WHERE document_id = ? AND id BETWEEN ? AND ? AND compacted = 0;
            """,
            (document_id, start_id, end_id),
        )
        conn.commit()
        return {"start_snapshot_id": start_id, "end_snapshot_id": end_id, "summary": summary, "summary_text": summary_text}
