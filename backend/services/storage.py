"""SQLite + thư mục file. Mọi đường dẫn do máy chủ sinh ra, không lấy từ tên người dùng gửi."""
import json
import shutil
import sqlite3
import threading
import time
import uuid
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, name TEXT, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS uploads(id TEXT PRIMARY KEY, project_id TEXT, name TEXT, size INTEGER, created REAL, file_id TEXT);
CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY, project_id TEXT, name TEXT, path TEXT, size INTEGER, info TEXT, created REAL);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, project_id TEXT, type TEXT, status TEXT, progress REAL,
  stage TEXT, error_code TEXT, error TEXT, result TEXT, created REAL, updated REAL);
"""


def new_id() -> str:
    return uuid.uuid4().hex


class Storage:
    def __init__(self, root: Path):
        self.root = root
        self.files_dir = root / "files"
        self.uploads_dir = root / "uploads"
        self.work_dir = root / "work"
        for d in (self.files_dir, self.uploads_dir, self.work_dir):
            d.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(root / "hoangsub.db", check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.executescript(SCHEMA)
            self._db.commit()

    def execute(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
            self._db.commit()
            return rows

    def one(self, sql: str, args: tuple = ()):
        rows = self.execute(sql, args)
        return rows[0] if rows else None

    def close(self):
        with self._lock:
            self._db.close()

    # ---- projects ----
    def touch_project(self, project_id: str, name: str | None = None):
        now = time.time()
        self.execute("INSERT OR IGNORE INTO projects VALUES(?,?,?,?)", (project_id, name or project_id, now, now))
        self.execute("UPDATE projects SET updated=?, name=COALESCE(?,name) WHERE id=?", (now, name, project_id))

    # ---- files ----
    def add_file(self, project_id: str, name: str, source: Path, info: dict | None = None) -> dict:
        file_id = new_id()
        target = self.files_dir / (file_id + Path(name).suffix.lower())
        shutil.move(str(source), target)
        self.execute("INSERT INTO files VALUES(?,?,?,?,?,?,?)",
                     (file_id, project_id, name, str(target), target.stat().st_size,
                      json.dumps(info or {}), time.time()))
        return self.file(file_id)

    def file(self, file_id: str) -> dict | None:
        row = self.one("SELECT * FROM files WHERE id=?", (file_id,))
        if row is None or not Path(row["path"]).exists():
            return None
        data = dict(row)
        data["info"] = json.loads(data["info"])
        return data

    def delete_project(self, project_id: str):
        for row in self.execute("SELECT path FROM files WHERE project_id=?", (project_id,)):
            Path(row["path"]).unlink(missing_ok=True)
        for row in self.execute("SELECT id FROM uploads WHERE project_id=?", (project_id,)):
            (self.uploads_dir / row["id"]).unlink(missing_ok=True)
        for table in ("files", "uploads", "jobs"):
            self.execute(f"DELETE FROM {table} WHERE project_id=?", (project_id,))
        self.execute("DELETE FROM projects WHERE id=?", (project_id,))

    def purge_older_than(self, days: int):
        limit = time.time() - days * 86400
        for row in self.execute("SELECT id, path FROM files WHERE created<?", (limit,)):
            Path(row["path"]).unlink(missing_ok=True)
            self.execute("DELETE FROM files WHERE id=?", (row["id"],))
        for row in self.execute("SELECT id FROM uploads WHERE created<?", (limit,)):
            (self.uploads_dir / row["id"]).unlink(missing_ok=True)
            self.execute("DELETE FROM uploads WHERE id=?", (row["id"],))
        self.execute("DELETE FROM jobs WHERE updated<? AND status IN ('completed','failed')", (limit,))
