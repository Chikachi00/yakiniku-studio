import contextlib
from io import BytesIO, StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import batch_translation
import gemini_api
import subtitles


class BatchTranslationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.responses = root / "responses"
        self.responses.mkdir()
        self.args = SimpleNamespace(out=root / "source", run=root / "run", responses=None,
                                    start=10.5, duration=4.0, glossary=None, batch_size=1)
        self.cues = [
            dict(id="u1", ja="はい", start_ms=10000, end_ms=11000),
            dict(id="u2", ja="次です", start_ms=11300, end_ms=12500),
            dict(id="u3", ja="これは原稿です", start_ms=13500, end_ms=15000),
        ]
        source = dict(schema=1, media="local.mp4", start_ms=10000, duration_ms=6000, cues=self.cues)
        self.source_hash = subtitles.fingerprint(source)
        self.initial_edits = dict(source_hash=self.source_hash, cues=[
            dict(id="u1", ja_edit="", zh="现有译文", note="手工备注"),
            dict(id="u2", ja_edit="次ですよ", zh="", note="本地备注"),
            dict(id="u3", ja_edit="", zh="", note=""),
        ], web_resolved=["u1"])
        subtitles.save(self.args.out / "source.ja.json", source)
        subtitles.save(self.args.out / "translation.json", self.initial_edits)

    def run_quietly(self):
        with contextlib.redirect_stdout(StringIO()):
            batch_translation.run(self.args)

    def reply(self, number):
        filename = f"{number:04}.json"
        request = subtitles.read(self.args.run / "requests" / filename)
        rows = [{"id": item["id"], "zh": "译文 " + item["id"], "note": "译文备注"} for item in request["cues"]]
        return filename, dict(request_id=request["request_id"], cues=rows)

    def test_resumes_from_accepted_batch_without_overwriting_source_or_existing_chinese(self):
        self.run_quietly()
        first_name, first_reply = self.reply(1)
        subtitles.save(self.responses / first_name, first_reply)
        self.args.responses = self.responses
        self.run_quietly()
        checkpoint = self.args.run / "accepted" / first_name
        self.assertTrue(checkpoint.is_file())
        self.assertFalse((self.args.run / "translated").exists())

        second_name, second_reply = self.reply(2)
        subtitles.save(self.responses / second_name, dict(second_reply, request_id="wrong"))
        with self.assertRaisesRegex(ValueError, "Batch 0002"):
            self.run_quietly()
        self.assertEqual(subtitles.read(checkpoint), first_reply)
        (self.responses / first_name).unlink()
        subtitles.save(self.responses / second_name, second_reply)
        self.run_quietly()

        result = self.args.run / "translated"
        rows, edits = subtitles.load_project(result)
        self.assertEqual([row["ja"] for row in rows], ["はい", "次ですよ", "これは原稿です"])
        self.assertEqual([(row["start_ms"], row["end_ms"]) for row in rows],
                         [(row["start_ms"], row["end_ms"]) for row in self.cues])
        self.assertEqual([row["zh"] for row in edits["cues"]], ["现有译文", "译文 u2", "译文 u3"])
        self.assertEqual(edits["cues"][1]["note"], "本地备注\n译文备注")
        self.assertEqual(edits["web_resolved"], ["u1"])
        self.assertEqual(subtitles.read(self.args.out / "translation.json"), self.initial_edits)
        self.assertTrue((result / "ja-zh.srt").is_file())
        self.assertTrue((result / "ja-zh.ass").is_file())

    def test_rejects_wrong_or_duplicate_ids_blank_chinese_and_timing_edits(self):
        request = dict(request_id="batch", cues=[{"id": "u2"}, {"id": "u3"}])
        correct = [{"id": "u2", "zh": "下一句"}, {"id": "u3", "zh": "这是原稿"}]
        invalid = [
            correct[:1],
            [correct[0], correct[0]],
            [correct[0], dict(correct[1], id="unexpected")],
            [correct[0], dict(correct[1], zh=" ")],
            [correct[0], dict(correct[1], start_ms=1234)],
        ]
        for rows in invalid:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                batch_translation.validate_reply(dict(request_id="batch", cues=rows), request)

    def test_mixed_versions_cannot_resume_the_same_run(self):
        self.run_quietly()
        self.initial_edits["cues"][1]["ja_edit"] = "修正"
        subtitles.save(self.args.out / "translation.json", self.initial_edits)
        with self.assertRaisesRegex(ValueError, "edits .*changed"):
            self.run_quietly()

    def test_two_writers_cannot_run_at_the_same_time(self):
        self.args.run.mkdir()
        with batch_translation.lock_run(self.args.run):
            with self.assertRaisesRegex(ValueError, "already open"):
                self.run_quietly()
        self.run_quietly()

    def test_gemini_retries_the_failing_batch_and_resumes_without_resending_the_first(self):
        self.args.gemini = "gemini-4-hydrogen"
        sent = []
        paused = True

        def provider(request, timeout):
            payload = json.loads(request.data)
            self.assertFalse(payload["store"])
            self.assertEqual([block["type"] for block in payload["input"]], ["text"])
            self.assertEqual(request.unredirected_hdrs["X-goog-api-key"], "test-key")
            context = json.loads(payload["input"][0]["text"].split("\n\n", 1)[1])
            cue_id = context["cues"][0]["id"]
            sent.append(cue_id)
            if paused and cue_id == "u3":
                raise HTTPError(gemini_api.ENDPOINT, 503, "private provider reason", {"Retry-After": "3"}, None)
            text = json.dumps({"cues": [{"id": cue_id, "zh": "简中 " + cue_id, "note": ""}]})
            return BytesIO(json.dumps({"status": "completed", "steps": [
                {"type": "model_output", "content": [{"type": "text", "text": text}]},
            ]}).encode())

        with (patch.object(gemini_api, "configured_key", return_value="test-key"),
              patch.object(gemini_api, "urlopen", side_effect=provider),
              patch.object(batch_translation, "sleep") as retry_sleep):
            with self.assertRaisesRegex(ValueError, r"Batch 0002.json.*HTTP 503.*resume"):
                self.run_quietly()
            self.assertEqual(sent, ["u2", "u3", "u3", "u3"])
            self.assertEqual(retry_sleep.call_count, 2)
            self.assertTrue(all(call.args[0] >= 3 for call in retry_sleep.call_args_list))
            self.assertTrue((self.args.run / "accepted/0001.json").is_file())
            self.assertFalse((self.args.run / "translated").exists())
            paused = False
            self.run_quietly()
        self.assertEqual(sent, ["u2", "u3", "u3", "u3", "u3"])
        self.assertTrue((self.args.run / "translated/ja-zh.ass").is_file())
        with patch.object(gemini_api, "configured_key", side_effect=AssertionError("Cached run needs no key")):
            self.run_quietly()

    def test_gemini_pauses_without_retrying_a_permission_error_or_long_wait(self):
        self.args.gemini = "gemini-4-hydrogen"
        for status, headers in ((403, None), (503, {"Retry-After": "120"})):
            with (self.subTest(status=status),
                  patch.object(gemini_api, "configured_key", return_value="test-key"),
                  patch.object(gemini_api, "urlopen", side_effect=HTTPError(gemini_api.ENDPOINT, status, "error", headers, None)) as send,
                  patch.object(batch_translation, "sleep") as wait):
                with self.assertRaisesRegex(ValueError, f"HTTP {status}"):
                    self.run_quietly()
                self.assertEqual(send.call_count, 1)
                wait.assert_not_called()

    def test_a_file_run_cannot_be_resumed_as_gemini(self):
        self.run_quietly()
        self.args.gemini = "gemini-4-hydrogen"
        with self.assertRaisesRegex(ValueError, "provider"):
            self.run_quietly()


if __name__ == "__main__":
    unittest.main()
