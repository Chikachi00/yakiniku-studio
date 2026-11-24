"""Send structured requests to the Gemini Developer API."""

import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/interactions"


class GeminiRequestError(RuntimeError):
    def __init__(self, message, status=None, retry_after=None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def configured_key():
    key = (os.environ.get("GEMINI_API_KEY") or "").strip() or (os.environ.get("GOOGLE_API_KEY") or "").strip()
    if not key:
        raise ValueError("Set GEMINI_API_KEY in the local environment before using the Gemini API.")
    return key


def request_json(model, inputs, schema, key):
    payload = {
        "model": model,
        "store": False,
        "input": inputs,
        "response_format": {"type": "text", "mime_type": "application/json", "schema": schema},
    }
    request = Request(
        ENDPOINT,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Api-Revision": "2026-05-20",
        },
        method="POST",
    )
    request.add_unredirected_header("X-goog-api-key", key)
    try:
        with urlopen(request, timeout=120) as response:
            interaction = json.load(response)
    except HTTPError as exc:
        reason = {
            400: "check the API key and request parameters",
            401: "check the Gemini API key",
            402: "check Gemini API billing",
            403: "check Gemini API access for the configured key",
            404: "check model availability for the configured project",
            429: "check Gemini API quota and billing",
        }.get(exc.code, "retry after checking the Gemini API status")
        after = exc.headers.get("Retry-After", "").strip() if exc.headers is not None else ""
        retry_after = int(after) if after.isascii() and after.isdigit() and len(after) <= 6 else None
        raise GeminiRequestError(f"Gemini request failed (HTTP {exc.code}): {reason}.",
                                 status=exc.code, retry_after=retry_after) from None
    except (URLError, TimeoutError):
        raise GeminiRequestError("Could not reach the Gemini API or the request timed out.") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise RuntimeError("Gemini returned an invalid API response.") from None

    if not isinstance(interaction, dict) or interaction.get("status") != "completed":
        raise RuntimeError("Gemini request did not complete.")
    chunks = []
    for step in interaction.get("steps") or []:
        if isinstance(step, dict) and step.get("type") == "model_output":
            for block in step.get("content") or []:
                if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                    chunks.append(block["text"])
    try:
        result = json.loads("".join(chunks))
    except json.JSONDecodeError:
        raise RuntimeError("Gemini returned no valid structured JSON.") from None
    if not isinstance(result, dict):
        raise RuntimeError("Gemini returned an unexpected structured response.")
    return result
