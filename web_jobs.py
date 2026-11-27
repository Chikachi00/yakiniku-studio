"""Disk-backed job checkpoints and diagnostics logs for the local workbench."""
from datetime import datetime, timezone
import logging
from pathlib import Path
from time import time_ns

import subtitles


MAX_JOB_LOGS = 40
MAX_ERROR_TAIL = 20


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def append_log(job: dict, message: str, *, level: str = "info", step: int | None = None) -> list[dict]:
    logs = list(job.get("logs") or [])
    logs.append({
        "at": utc_now_iso(),
        "step": job.get("step", 0) if step is None else step,
        "level": level,
        "message": str(message)[:500],
    })
    return logs[-MAX_JOB_LOGS:]


def tail_lines(text: str, limit: int = MAX_ERROR_TAIL) -> list[str]:
    if not text:
        return []
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    return lines[-limit:]


class JobStore:
    def __init__(self, output: Path):
        self.directory = output / ".web-jobs"
        self.jobs = {}
        for path in self.directory.glob("*.json"):
            try:
                job = subtitles.read(path)
                if (job["id"] != path.stem or job["project"] != f"web-{path.stem}"
                        or not 0 <= job["completed"] <= job["total"]
                        or job["state"] not in {"running", "interrupted", "error", "done"}):
                    raise ValueError("inconsistent checkpoint")
            except (KeyError, TypeError, ValueError, OSError) as error:
                logging.getLogger(__name__).warning("Skipping job checkpoint %s: %s", path.name, error)
                continue
            if job["state"] == "running":
                job = self.save(
                    job,
                    state="interrupted",
                    label="处理已中断，可以继续",
                    error="",
                    available=has_draft(output / job["project"]),
                    logs=append_log(job, "检测到上次处理中断，已自动恢复为可续跑状态", level="warn"),
                )
            self.jobs[job["id"]] = job

    def save(self, job, **changes):
        record = dict(job, **changes, updated_ns=time_ns())
        subtitles.save(self.directory / f"{record['id']}.json", record)
        self.jobs[record["id"]] = record
        return record

    def recoverable(self):
        unfinished = (job for job in self.jobs.values() if job["state"] != "done")
        return sorted(unfinished, key=lambda job: (job["state"] == "running", job["updated_ns"]), reverse=True)

    def recent(self, limit: int = 20):
        ordered = sorted(
            self.jobs.values(),
            key=lambda job: (job["state"] == "running", job.get("updated_ns", 0)),
            reverse=True,
        )
        return ordered[:limit]


def has_draft(folder: Path) -> bool:
    return (folder / "source.ja.json").is_file() and (folder / "translation.json").is_file()


def public_job(job):
    keys = ("id", "project", "media_name", "state", "label", "step", "completed", "total", "available", "error")
    return {key: job[key] for key in keys}


def job_diagnostics(job: dict, *, kind: str = "subtitle") -> dict:
    return {
        "id": job["id"],
        "kind": kind,
        "project": job["project"],
        "name": job.get("name") or job.get("media_name") or job["project"],
        "state": job["state"],
        "label": job["label"],
        "step": job.get("step", 0),
        "completed": job.get("completed", 0),
        "total": job.get("total", 0),
        "available": bool(job.get("available", False)),
        "error": job.get("error", ""),
        "error_tail": list(job.get("error_tail") or []),
        "logs": list(job.get("logs") or []),
        "updated_ns": int(job.get("updated_ns", 0)),
    }


def media_snapshot(path: Path):
    file = path.stat()
    return {"name": path.name, "size": file.st_size, "mtime_ns": file.st_mtime_ns}
