"""Hàng đợi công việc: pending -> processing -> completed | failed."""
import json
import logging
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from services.errors import Cancelled, ServiceError
from services.storage import new_id

log = logging.getLogger("hoangsub.jobs")


class JobContext:
    def __init__(self, queue: "JobQueue", job_id: str):
        self._queue = queue
        self.id = job_id
        self.cancelled = threading.Event()
        self.deadline = None
        self._range = (0.0, 1.0)
        self._last = 0.0

    def check(self):
        if self.cancelled.is_set():
            raise Cancelled()
        if self.deadline and time.monotonic() > self.deadline:
            raise ServiceError("timeout", "Công việc chạy quá thời gian cho phép.", 504)

    def stage(self, name: str, start: float, end: float):
        self._range = (start, end)
        self._queue.storage.execute("UPDATE jobs SET stage=?, progress=?, updated=? WHERE id=?",
                                    (name, start, time.time(), self.id))

    def progress(self, fraction: float):
        start, end = self._range
        value = start + (end - start) * min(max(fraction, 0.0), 1.0)
        if value - self._last >= 0.01 or fraction >= 1:
            self._last = value
            self._queue.storage.execute("UPDATE jobs SET progress=?, updated=? WHERE id=?",
                                        (min(value, 0.99), time.time(), self.id))


class JobQueue:
    def __init__(self, settings, storage):
        self.settings = settings
        self.storage = storage
        self._pool = ThreadPoolExecutor(max_workers=max(1, settings.job_workers), thread_name_prefix="job")
        self._active: dict[str, JobContext] = {}
        storage.execute("UPDATE jobs SET status='failed', error_code='interrupted', "
                        "error='Máy chủ khởi động lại khi đang xử lý. Hãy chạy lại.' "
                        "WHERE status IN ('pending','processing')")

    def submit(self, project_id: str, job_type: str, work) -> dict:
        """[work](job, workdir) trả về dict kết quả."""
        job_id = new_id()
        now = time.time()
        self.storage.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                             (job_id, project_id, job_type, "pending", 0.0, "Đang chờ", None, None, None, now, now))
        self.storage.touch_project(project_id)
        context = self._active[job_id] = JobContext(self, job_id)
        self._pool.submit(self._run, context, work)
        return self.get(job_id)

    def _finish(self, job_id: str, **fields):
        columns = ", ".join(f"{k}=?" for k in fields)
        self.storage.execute(f"UPDATE jobs SET {columns}, updated=? WHERE id=?", (*fields.values(), time.time(), job_id))

    def _run(self, job: JobContext, work):
        workdir = self.storage.work_dir / job.id
        try:
            job.check()
            job.deadline = time.monotonic() + self.settings.job_timeout_minutes * 60
            workdir.mkdir(parents=True, exist_ok=True)
            self._finish(job.id, status="processing", stage="Đang xử lý")
            result = work(job, workdir)
            job.check()
            self._finish(job.id, status="completed", progress=1.0, stage="Hoàn tất",
                         result=json.dumps(result, ensure_ascii=False))
        except Cancelled:
            self._finish(job.id, status="failed", error_code="cancelled", error="Đã huỷ theo yêu cầu.")
        except ServiceError as exc:
            self._finish(job.id, status="failed", error_code=exc.code, error=self.settings.scrub(exc.message))
        except Exception as exc:  # lỗi không lường trước: ghi log, báo ngắn gọn
            log.error("job %s failed: %s", job.id, self.settings.scrub(repr(exc)))
            self._finish(job.id, status="failed", error_code="internal",
                         error=f"Lỗi máy chủ ({type(exc).__name__}). Xem log máy chủ.")
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
            self._active.pop(job.id, None)

    def get(self, job_id: str) -> dict | None:
        row = self.storage.one("SELECT * FROM jobs WHERE id=?", (job_id,))
        if row is None:
            return None
        return {"job_id": row["id"], "project_id": row["project_id"], "type": row["type"], "status": row["status"],
                "progress": round(row["progress"], 3), "stage": row["stage"],
                "error": None if row["error"] is None else {"code": row["error_code"], "message": row["error"]},
                "result": json.loads(row["result"]) if row["result"] else None}

    def cancel(self, job_id: str) -> bool:
        context = self._active.get(job_id)
        if context is None:
            return False
        context.cancelled.set()
        return True

    def shutdown(self):
        for context in list(self._active.values()):
            context.cancelled.set()
        self._pool.shutdown(wait=True, cancel_futures=True)
