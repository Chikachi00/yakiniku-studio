"""Disk-backed job checkpoints for the single-user subtitle workbench."""
import logging
from pathlib import Path
from time import time_ns

import subtitles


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
                job = self.save(job, state="interrupted", label="处理已中断，可以继续",
                                error="", available=has_draft(output / job["project"]))
            self.jobs[job["id"]] = job

    def save(self, job, **changes):
        record = dict(job, **changes, updated_ns=time_ns())
        subtitles.save(self.directory / f"{record['id']}.json", record)
        self.jobs[record["id"]] = record
        return record

    def recoverable(self):
        unfinished = (job for job in self.jobs.values() if job["state"] != "done")
        return sorted(unfinished, key=lambda job: (job["state"] == "running", job["updated_ns"]), reverse=True)


def has_draft(folder: Path) -> bool:
    return (folder / "source.ja.json").is_file() and (folder / "translation.json").is_file()


def public_job(job):
    keys = ("id", "project", "media_name", "state", "label", "step", "completed", "total", "available", "error")
    return {key: job[key] for key in keys}


def media_snapshot(path: Path):
    file = path.stat()
    return {"name": path.name, "size": file.st_size, "mtime_ns": file.st_mtime_ns}
