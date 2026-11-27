from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient

import studio_web
import subtitles
from cue_split import apply_delete, apply_merge, apply_restore, apply_split, split_hints


class CueSplitTests(unittest.TestCase):
    def test_supported_sentence_boundary_keeps_edited_text(self):
        cue = dict(start_ms=1000, end_ms=7000, ja="暖房をつけます。そうですね。", zh="把暖气开了。是啊。")
        words = [dict(start_ms=1000, end_ms=3600, text="弾棒をつけます。"),
                 dict(start_ms=4000, end_ms=7000, text="そうですね。")]
        suggestion, = split_hints(cue, words, [3800])
        self.assertEqual(suggestion["at_ms"], 3800)
        self.assertEqual(suggestion["left"], {"ja": "暖房をつけます。", "zh": "把暖气开了。"})
        self.assertEqual(suggestion["right"], {"ja": "そうですね。", "zh": "是啊。"})
        self.assertIn("第二套转写", suggestion["reason"])

    def test_split_preserves_original_cue_and_partitions_time(self):
        source = [dict(id="u0001", start_ms=1000, end_ms=7000, ja="暖房をつけます。そうですね。")]
        edits = {"cues": [dict(id="u0001", ja_edit="", zh="把暖气开了。是啊。")]}
        left = dict(ja="暖房をつけます。", zh="把暖气开了。")
        right = dict(ja="そうですね。", zh="是啊。")
        with self.assertRaises(ValueError):
            apply_split(source, edits, "u0001", 1000, left, right, "split1")
        apply_split(source, edits, "u0001", 3800, left, right, "split1")
        rows = subtitles.merged_cues(source, edits)
        self.assertEqual(source[0]["end_ms"], 7000)
        self.assertEqual([(item["id"], item["start_ms"], item["end_ms"]) for item in rows],
                         [("u0001", 1000, 3800), ("split1", 3800, 7000)])
        self.assertEqual(rows[1]["split_from"], "u0001")

    def test_merge_adjacent_cues_preserves_source_and_combines_text(self):
        source = [
            dict(id="u0001", start_ms=1000, end_ms=3000, ja="函館に"),
            dict(id="u0002", start_ms=3100, end_ms=5200, ja="着きました。"),
            dict(id="u0003", start_ms=6000, end_ms=8000, ja="寒いですね。"),
        ]
        edits = {"cues": [
            dict(id="u0001", ja_edit="", zh="到了函馆", note="注意地名"),
            dict(id="u0002", ja_edit="", zh="啦。", note="", speaker="梨子"),
            dict(id="u0003", ja_edit="", zh="好冷啊。", note=""),
        ], "web_resolved": ["u0001", "u0002"]}

        kept = apply_merge(source, edits, "u0001", "u0002")
        self.assertEqual(kept, "u0001")
        self.assertEqual(source[0]["end_ms"], 3000)
        rows = subtitles.merged_cues(source, edits)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["start_ms"], 1000)
        self.assertEqual(rows[0]["end_ms"], 5200)
        self.assertEqual(rows[0]["ja"], "函館に 着きました。")
        self.assertEqual(rows[0]["zh"], "到了函馆 啦。")
        self.assertEqual(rows[0]["speaker"], "梨子")
        self.assertEqual(edits["deleted"], ["u0002"])
        self.assertEqual(edits["web_resolved"], [])

        with self.assertRaises(ValueError):
            apply_merge(source, edits, "u0003")

    def test_delete_and_restore_cue_non_destructive(self):
        source = [
            dict(id="u0001", start_ms=1000, end_ms=2500, ja="あー"),
            dict(id="u0002", start_ms=3000, end_ms=5000, ja="こんにちは"),
        ]
        edits = {"cues": [
            dict(id="u0001", ja_edit="", zh="啊", note=""),
            dict(id="u0002", ja_edit="", zh="你好", note=""),
        ]}

        next_id = apply_delete(source, edits, "u0001")
        self.assertEqual(next_id, "u0002")
        self.assertEqual([r["id"] for r in subtitles.merged_cues(source, edits)], ["u0002"])

        with self.assertRaises(ValueError):
            apply_delete(source, edits, "u0002")

        restored = apply_restore(source, edits, "u0001")
        self.assertEqual(restored, "u0001")
        self.assertNotIn("deleted", edits)
        self.assertEqual([r["id"] for r in subtitles.merged_cues(source, edits)], ["u0001", "u0002"])


class TimelineApiTests(unittest.TestCase):
    def _make_project(self, root: Path):
        out = root / "data/output/subtitles/demo"
        source = dict(
            schema=1, media="demo.mp4", media_size=1024, audio_track=0,
            start_ms=0, duration_ms=10000, model="small", language="ja", prompt="",
            cues=[
                dict(id="u0001", start_ms=1000, end_ms=3000, ja="おはよう。"),
                dict(id="u0002", start_ms=3200, end_ms=5000, ja="今日もいい天気ですね。"),
                dict(id="u0003", start_ms=6000, end_ms=8000, ja="行きましょう。"),
            ],
        )
        subtitles.save(out / "source.ja.json", source)
        subtitles.save(out / "translation.json", dict(
            source_hash=subtitles.fingerprint(source),
            cues=[
                dict(id="u0001", ja_edit="", zh="早上好。", note=""),
                dict(id="u0002", ja_edit="", zh="今天天气也很好呢。", note=""),
                dict(id="u0003", ja_edit="", zh="我们出发吧。", note=""),
            ],
        ))
        return out

    def test_retime_merge_delete_restore_and_export(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            project_dir = self._make_project(root)
            client = TestClient(studio_web.create_app(root), base_url="http://127.0.0.1")

            project = client.get("/api/projects/demo").json()
            rev = project["revision"]

            # 1. Invalid timing (< 100ms) rejected with 422
            bad = client.put("/api/projects/demo", json={
                "revision": rev,
                "cues": [dict(id="u0001", ja="おはよう。", zh="早上好。", note="", resolved=False, start=1000, end=1050)],
            })
            self.assertEqual(bad.status_code, 422)

            # 2. Valid timing nudge saved
            ok = client.put("/api/projects/demo", json={
                "revision": rev,
                "cues": [dict(id="u0001", ja="おはよう。", zh="早上好。", note="", resolved=False, start=900, end=3100)],
            })
            self.assertEqual(ok.status_code, 200)
            rev = ok.json()["revision"]

            # 3. Merge u0001 + u0002
            merged_res = client.post("/api/projects/demo/merge", json={"revision": rev, "id": "u0001", "next_id": "u0002"})
            self.assertEqual(merged_res.status_code, 200)
            merged_proj = merged_res.json()["project"]
            self.assertEqual([c["id"] for c in merged_proj["cues"]], ["u0001", "u0003"])
            self.assertEqual(merged_proj["cues"][0]["start"], 900)
            self.assertEqual(merged_proj["cues"][0]["end"], 5000)
            self.assertEqual(merged_proj["cues"][0]["ja"], "おはよう。今日もいい天気ですね。")
            self.assertEqual([c["id"] for c in merged_proj["deleted_cues"]], ["u0002"])
            rev = merged_proj["revision"]

            # 4. Delete u0003
            del_res = client.post("/api/projects/demo/delete-cue", json={"revision": rev, "id": "u0003"})
            self.assertEqual(del_res.status_code, 200)
            del_proj = del_res.json()["project"]
            self.assertEqual([c["id"] for c in del_proj["cues"]], ["u0001"])
            self.assertEqual(len(del_proj["deleted_cues"]), 2)
            rev = del_proj["revision"]

            # 5. Cannot delete the last remaining cue
            last_del = client.post("/api/projects/demo/delete-cue", json={"revision": rev, "id": "u0001"})
            self.assertEqual(last_del.status_code, 422)

            # 6. Restore u0003
            rest_res = client.post("/api/projects/demo/restore-cue", json={"revision": rev, "id": "u0003"})
            self.assertEqual(rest_res.status_code, 200)
            rest_proj = rest_res.json()["project"]
            self.assertEqual([c["id"] for c in rest_proj["cues"]], ["u0001", "u0003"])

            # 7. Export SRT & ASS succeed and reflect updated timeline (2 cues, not deleted u0002)
            srt_res = client.post("/api/projects/demo/export/ja-zh.srt")
            self.assertEqual(srt_res.status_code, 200)
            self.assertIn("00:00:00,900 --> 00:00:05,000", srt_res.text)
            self.assertIn("00:00:06,000 --> 00:00:08,000", srt_res.text)
            ass_res = client.post("/api/projects/demo/export/ja-zh.ass")
            self.assertEqual(ass_res.status_code, 200)
            self.assertIn("Dialogue:", ass_res.text)

            # 8. Original source.ja.json remains untouched
            original_source = subtitles.read(project_dir / "source.ja.json")
            self.assertEqual(len(original_source["cues"]), 3)
            self.assertEqual(original_source["cues"][0]["start_ms"], 1000)
