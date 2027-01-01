import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path("data/copilot.db")


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS job_queue (
            job_id TEXT PRIMARY KEY,
            company TEXT NOT NULL,
            title TEXT NOT NULL,
            location TEXT,
            url TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            match_score REAL NOT NULL,
            matched_skills TEXT NOT NULL,
            missing_skills TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING'
                CHECK (status IN ('PENDING', 'APPLIED', 'SKIPPED')),
            ai_resume TEXT NOT NULL DEFAULT '',
            ai_cover_letter TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        );
        """
    )
    existing = {
        row["name"] for row in conn.execute("PRAGMA table_info(job_queue);").fetchall()
    }
    for col, ddl in (
        ("description", "ALTER TABLE job_queue ADD COLUMN description TEXT NOT NULL DEFAULT '';"),
        ("ai_resume", "ALTER TABLE job_queue ADD COLUMN ai_resume TEXT NOT NULL DEFAULT '';"),
        ("ai_cover_letter", "ALTER TABLE job_queue ADD COLUMN ai_cover_letter TEXT NOT NULL DEFAULT '';"),
    ):
        if col not in existing:
            conn.execute(ddl)

    # Rebuild table safely if migrating from legacy schema containing PENDING_REVIEW
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='job_queue';"
    ).fetchone()
    schema_sql = (row["sql"] if row else "") or ""

    if "PENDING_REVIEW" in schema_sql:
        conn.executescript(
            """
            PRAGMA foreign_keys=off;
            BEGIN TRANSACTION;
            CREATE TABLE job_queue_new (
                job_id TEXT PRIMARY KEY,
                company TEXT NOT NULL,
                title TEXT NOT NULL,
                location TEXT,
                url TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                match_score REAL NOT NULL,
                matched_skills TEXT NOT NULL,
                missing_skills TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING'
                    CHECK (status IN ('PENDING', 'APPLIED', 'SKIPPED')),
                ai_resume TEXT NOT NULL DEFAULT '',
                ai_cover_letter TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );
            INSERT INTO job_queue_new (
                job_id, company, title, location, url, description,
                match_score, matched_skills, missing_skills, status,
                ai_resume, ai_cover_letter, updated_at
            )
            SELECT
                job_id, company, title, location, url,
                COALESCE(description, ''),
                match_score, matched_skills, missing_skills,
                CASE WHEN status IN ('NEW', 'PENDING_REVIEW') THEN 'PENDING' ELSE status END,
                COALESCE(ai_resume, ''),
                COALESCE(ai_cover_letter, ''),
                updated_at
            FROM job_queue;
            DROP TABLE job_queue;
            ALTER TABLE job_queue_new RENAME TO job_queue;
            COMMIT;
            PRAGMA foreign_keys=on;
            """
        )
    else:
        conn.commit()


def upsert_job(conn: sqlite3.Connection, record: dict) -> str:
    """Inserts new jobs as PENDING; preserves existing APPLIED/SKIPPED status."""
    now = datetime.now(timezone.utc).isoformat()
    existing = conn.execute(
        "SELECT status FROM job_queue WHERE job_id = ?;", (record["job_id"],)
    ).fetchone()

    with conn:
        conn.execute(
            """
            INSERT INTO job_queue (
                job_id, company, title, location, url, description,
                match_score, matched_skills, missing_skills, status, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)
            ON CONFLICT(job_id) DO UPDATE SET
                location = excluded.location,
                description = CASE
                    WHEN excluded.description != '' THEN excluded.description
                    ELSE job_queue.description
                END,
                match_score = excluded.match_score,
                matched_skills = excluded.matched_skills,
                missing_skills = excluded.missing_skills,
                updated_at = excluded.updated_at;
            """,
            (
                record["job_id"],
                record["company"],
                record["title"],
                record.get("location", ""),
                record["url"],
                record.get("description", ""),
                record["match_score"],
                ", ".join(record["matched_skills"]),
                ", ".join(record["missing_skills"]),
                now,
            ),
        )
    return existing["status"] if existing else "NEW"


def list_jobs_by_status(conn: sqlite3.Connection, status: str) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM job_queue WHERE status = ? ORDER BY match_score DESC, updated_at DESC;",
        (status,),
    ).fetchall()
    return [dict(r) for r in rows]


def list_jobs(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM job_queue ORDER BY match_score DESC, company ASC;"
    ).fetchall()
    return [dict(r) for r in rows]


def set_job_status(conn: sqlite3.Connection, job_id: str, status: str) -> None:
    if status not in ("PENDING", "APPLIED", "SKIPPED"):
        raise ValueError(f"Invalid status: {status}")
    now = datetime.now(timezone.utc).isoformat()
    with conn:
        conn.execute(
            "UPDATE job_queue SET status = ?, updated_at = ? WHERE job_id = ?;",
            (status, now, job_id),
        )


def get_job(conn: sqlite3.Connection, job_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM job_queue WHERE job_id = ?;", (job_id,)).fetchone()
    return dict(row) if row else None


def save_packet(conn: sqlite3.Connection, job_id: str, resume_text: str, cover_letter: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with conn:
        conn.execute(
            """
            UPDATE job_queue
            SET ai_resume = ?, ai_cover_letter = ?, updated_at = ?
            WHERE job_id = ?;
            """,
            (resume_text, cover_letter, now, job_id),
        )
