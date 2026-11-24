import base64
import io
import json
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

import gemini_audio
import gemini_api


class GeminiAudioTests(unittest.TestCase):
    def test_sends_wav_as_audio_and_uses_only_model_output(self):
        reply = {
            "status": "completed",
            "steps": [
                {"type": "thought", "content": [{"type": "text", "text": "ignored"}]},
                {"type": "model_output", "content": [{"type": "text", "text": '{"segments": []}'}]},
            ],
        }
        with patch.object(gemini_api, "urlopen", return_value=io.BytesIO(json.dumps(reply).encode())) as send:
            self.assertEqual(gemini_audio.review_clip(b"synthetic-wav", 2000, "gemini-4-neon", "test-key"), [])
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, gemini_api.ENDPOINT)
        self.assertNotIn("test-key", request.full_url)
        self.assertEqual(request.unredirected_hdrs["X-goog-api-key"], "test-key")
        payload = json.loads(request.data)
        self.assertFalse(payload["store"])
        self.assertEqual(payload["input"][1], {
            "type": "audio", "mime_type": "audio/wav",
            "data": base64.b64encode(b"synthetic-wav").decode("ascii"),
        })

    def test_offsets_overlapping_segments_to_the_original_timeline(self):
        original = dict(start_ms=140, end_ms=800, ja="うん", zh="嗯", confidence="clear", overlap=True)
        cues = gemini_audio.on_media_timeline([original], 120000, 1000)
        self.assertEqual(cues, [dict(original, start_ms=120140, end_ms=120800)])
        with self.assertRaisesRegex(RuntimeError, "outside the clip"):
            gemini_audio.on_media_timeline([original], 120000, 799)

    def test_http_error_message_does_not_echo_provider_details(self):
        error = HTTPError(gemini_api.ENDPOINT, 403, "provider message containing credentials", None, None)
        with patch.object(gemini_api, "urlopen", side_effect=error):
            with self.assertRaisesRegex(RuntimeError, r"HTTP 403\): check Gemini API access"):
                gemini_audio.review_clip(b"synthetic-wav", 2000, "gemini-4-neon", "test-key")


if __name__ == "__main__":
    unittest.main()
