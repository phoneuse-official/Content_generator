from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .models import InputAsset, JobRecord, JobStatus, RevisionManifest, utc_now


class Store:
    def __init__(self, database_path: Path):
        self.database_path = database_path
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")
        return connection

    def _initialize(self) -> None:
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS assets (
                    id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    imported_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    request_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    error TEXT NOT NULL DEFAULT '',
                    current_revision_id TEXT,
                    export_path TEXT
                );
                CREATE TABLE IF NOT EXISTS revisions (
                    id TEXT PRIMARY KEY,
                    job_id TEXT NOT NULL REFERENCES jobs(id),
                    parent_revision_id TEXT,
                    reason TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS review_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    revision_id TEXT NOT NULL REFERENCES revisions(id),
                    deck_id TEXT NOT NULL,
                    slide_id TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    note TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS revisions_job_idx ON revisions(job_id, created_at);
                CREATE INDEX IF NOT EXISTS review_revision_idx ON review_events(revision_id, id);
                """
            )
            db.execute(
                "UPDATE jobs SET status=?, error=? WHERE status IN (?, ?, ?, ?, ?)",
                (
                    JobStatus.FAILED,
                    "The previous local process stopped while this job was running. Retry the job.",
                    JobStatus.ANALYZING,
                    JobStatus.PLANNING,
                    JobStatus.RENDERING,
                    JobStatus.QA,
                    JobStatus.QUEUED,
                ),
            )

    def add_asset(self, asset: InputAsset) -> None:
        with self._lock, self._connect() as db:
            db.execute(
                "INSERT INTO assets(id, payload_json, imported_at) VALUES (?, ?, ?)",
                (asset.id, asset.model_dump_json(), asset.imported_at),
            )

    def get_asset(self, asset_id: str) -> InputAsset | None:
        with self._connect() as db:
            row = db.execute("SELECT payload_json FROM assets WHERE id=?", (asset_id,)).fetchone()
        return InputAsset.model_validate_json(row["payload_json"]) if row else None

    def list_assets(self, limit: int = 200) -> list[InputAsset]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT payload_json FROM assets ORDER BY imported_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [InputAsset.model_validate_json(row["payload_json"]) for row in rows]

    def create_job(self, job: JobRecord) -> None:
        with self._lock, self._connect() as db:
            db.execute(
                """INSERT INTO jobs(
                    id, status, request_json, created_at, updated_at, error,
                    current_revision_id, export_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    job.id,
                    job.status,
                    job.request.model_dump_json(),
                    job.created_at,
                    job.updated_at,
                    job.error,
                    job.current_revision_id,
                    job.export_path,
                ),
            )

    def update_job(
        self,
        job_id: str,
        *,
        status: JobStatus | None = None,
        error: str | None = None,
        current_revision_id: str | None = None,
        export_path: str | None = None,
    ) -> JobRecord:
        assignments = ["updated_at=?"]
        values: list[Any] = [utc_now()]
        for column, value in (
            ("status", status),
            ("error", error),
            ("current_revision_id", current_revision_id),
            ("export_path", export_path),
        ):
            if value is not None:
                assignments.append(f"{column}=?")
                values.append(str(value))
        values.append(job_id)
        with self._lock, self._connect() as db:
            db.execute(f"UPDATE jobs SET {', '.join(assignments)} WHERE id=?", values)
        job = self.get_job(job_id)
        if not job:
            raise KeyError(f"Unknown job: {job_id}")
        return job

    def get_job(self, job_id: str) -> JobRecord | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return self._job_from_row(row) if row else None

    def list_jobs(self, limit: int = 100) -> list[JobRecord]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [self._job_from_row(row) for row in rows]

    @staticmethod
    def _job_from_row(row: sqlite3.Row) -> JobRecord:
        return JobRecord(
            id=row["id"],
            status=row["status"],
            request=json.loads(row["request_json"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            error=row["error"],
            current_revision_id=row["current_revision_id"],
            export_path=row["export_path"],
        )

    def save_revision(self, revision: RevisionManifest) -> None:
        with self._lock, self._connect() as db:
            db.execute(
                """INSERT INTO revisions(
                    id, job_id, parent_revision_id, reason, created_at, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    revision.id,
                    revision.job_id,
                    revision.parent_revision_id,
                    revision.reason,
                    revision.created_at,
                    revision.model_dump_json(),
                ),
            )

    def get_revision(self, revision_id: str) -> RevisionManifest | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT payload_json FROM revisions WHERE id=?", (revision_id,)
            ).fetchone()
        return RevisionManifest.model_validate_json(row["payload_json"]) if row else None

    def add_review_event(
        self,
        revision_id: str,
        deck_id: str,
        slide_id: str,
        decision: str,
        note: str,
    ) -> None:
        with self._lock, self._connect() as db:
            db.execute(
                """INSERT INTO review_events(
                    revision_id, deck_id, slide_id, decision, note, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)""",
                (revision_id, deck_id, slide_id, decision, note, utc_now()),
            )

    def review_state(self, revision_id: str) -> dict[str, str]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT slide_id, decision FROM review_events WHERE revision_id=? ORDER BY id",
                (revision_id,),
            ).fetchall()
        return {row["slide_id"]: row["decision"] for row in rows}
