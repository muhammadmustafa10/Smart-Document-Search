import hashlib
import sqlite3
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "documents.sqlite3"

def _connect():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_db():
    with _connect() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            file_type TEXT NOT NULL,
            file_size INTEGER NOT NULL,
            sha256 TEXT NOT NULL UNIQUE,
            stored_path TEXT NOT NULL,
            uploaded_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS text_segments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL,
            location TEXT NOT NULL,
            segment_text TEXT NOT NULL,
            FOREIGN KEY(document_id) REFERENCES documents(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_segments_document
            ON text_segments(document_id);
        CREATE INDEX IF NOT EXISTS idx_documents_hash
            ON documents(sha256);
        CREATE TABLE IF NOT EXISTS searches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            query_text TEXT NOT NULL,
            result_count INTEGER NOT NULL,
            search_type TEXT NOT NULL,
            searched_at TEXT NOT NULL
        );
        """)

def add_document(name, file_type, file_size, file_bytes, segments):
    digest = hashlib.sha256(file_bytes).hexdigest()
    init_db()
    with _connect() as conn:
        existing = conn.execute(
            "SELECT id FROM documents WHERE sha256 = ?", (digest,)
        ).fetchone()
        if existing:
            return {"status": "duplicate", "document_id": existing["id"]}

        safe_name = Path(name).name
        target = UPLOAD_DIR / f"{digest}_{safe_name}"
        target.write_bytes(file_bytes)
        cur = conn.execute(
            """INSERT INTO documents
            (name, file_type, file_size, sha256, stored_path, uploaded_at)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (safe_name, file_type, file_size, digest, str(target),
             datetime.now(timezone.utc).isoformat(timespec="seconds"))
        )
        document_id = cur.lastrowid
        conn.executemany(
            "INSERT INTO text_segments(document_id, location, segment_text) VALUES (?, ?, ?)",
            [(document_id, s["location"], s["text"]) for s in segments if s.get("text", "").strip()]
        )
        return {"status": "added", "document_id": document_id}

def list_documents():
    init_db()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, name, file_type, file_size, uploaded_at FROM documents ORDER BY uploaded_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]

def get_segments(document_ids=None):
    init_db()
    sql = """SELECT d.id AS document_id, d.name, d.file_type,
                    s.location, s.segment_text
             FROM text_segments s JOIN documents d ON d.id=s.document_id"""
    params = []
    if document_ids:
        placeholders = ",".join("?" for _ in document_ids)
        sql += f" WHERE d.id IN ({placeholders})"
        params.extend(document_ids)
    sql += " ORDER BY d.name COLLATE NOCASE, s.location"
    with _connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]

def delete_document(document_id):
    init_db()
    with _connect() as conn:
        row = conn.execute(
            "SELECT stored_path FROM documents WHERE id=?", (document_id,)
        ).fetchone()
        conn.execute("DELETE FROM documents WHERE id=?", (document_id,))
    if row:
        Path(row["stored_path"]).unlink(missing_ok=True)

def save_search(query_text, result_count, search_type="exact"):
    init_db()
    with _connect() as conn:
        conn.execute(
            "INSERT INTO searches(query_text, result_count, search_type, searched_at) VALUES (?, ?, ?, ?)",
            (query_text, result_count, search_type,
             datetime.now(timezone.utc).isoformat(timespec="seconds"))
        )

def search_history(limit=200):
    init_db()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, query_text, result_count, search_type, searched_at "
            "FROM searches ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]
