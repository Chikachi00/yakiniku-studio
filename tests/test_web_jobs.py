import tempfile
import unittest
from pathlib import Path

import subtitles
from web_jobs import JobStore, public_job


def job_record(state="running"):
    return dict(
        id="test",
        project="web-test",
        media_name="sample.wav",
        input={"name": "sample.wav", "size": 1, "mtime_ns": 1},
        request={"media": "known-source", "start": 0, "duration": 30, "neon": True},
        state=state,
        label="正在用 Neon 翻译",
        step=3,
        completed=2,
        total=4,
        available=False,
        error="",
    )


class JobStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name)
        self.store = JobStore(self.output)

    def test_recover_interrupted_stage_and_partial_draft(self):
        self.store.save(job_record())
        draft = self.output / "web-test"
        subtitles.save(draft / "source.ja.json", {})
        subtitles.save(draft / "translation.json", {})

        reopened = JobStore(self.output)
        record = reopened.jobs["test"]
        self.assertEqual(record["state"], "interrupted")
        self.assertEqual(record["completed"], 2)
        self.assertEqual(record["step"], 3)
        self.assertTrue(record["available"])
        self.assertEqual(JobStore(self.output).jobs["test"], record)

    def test_completed_jobs_remain_addressable_but_stop_showing_as_pending(self):
        initial = self.store.save(job_record("error"), error="Neon unavailable")
        self.store.save(initial, state="done", step=4, completed=4, available=True, error="")

        reopened = JobStore(self.output)
        self.assertEqual(reopened.recoverable(), [])
        self.assertEqual(reopened.jobs["test"]["state"], "done")

    def test_public_status_keeps_request_and_file_identity_private(self):
        status = public_job(self.store.save(job_record()))
        self.assertEqual(status["completed"], 2)
        self.assertNotIn("request", status)
        self.assertNotIn("input", status)
