"""The three services. Written from their documentation of December 2026."""

import base64
import json
import logging
from functools import partial
from typing import Any

from app.payments.base import Asker, ProviderDown, ask, part
from app.second_look.base import (
    INSTRUCTIONS,
    MAX_TOKENS,
    SCHEMA,
    TIMEOUT_S,
    Question,
    Reply,
    ServiceDown,
)
from app.sources.http import secure

log = logging.getLogger(__name__)


def _picture(question: Question) -> str:
    return base64.standard_b64encode(question.jpeg).decode()


def _number(value: Any) -> int:
    return value if isinstance(value, int) and value >= 0 else 0


class Claude:
    """https://platform.claude.com/docs/en/build-with-claude/structured-outputs"""

    name, title, usual = "claude", "Claude", "claude-opus-5-6"
    grid = None

    def __init__(self, key: str, model: str, http_client: Any = None) -> None:
        # Loaded only when it is used: it is large.
        import anthropic

        self.model = model
        self._errors = anthropic
        self._client = anthropic.Anthropic(
            api_key=key,
            timeout=TIMEOUT_S,
            max_retries=1,
            http_client=http_client or anthropic.DefaultHttpxClient(verify=secure()),
        )

    def look(self, question: Question) -> Reply:
        try:
            answer = self._client.messages.create(
                model=self.model,
                max_tokens=MAX_TOKENS,
                system=INSTRUCTIONS,
                output_config={
                    "effort": "medium",
                    "format": {"type": "json_schema", "schema": SCHEMA},
                },
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": "image/jpeg",
                                    "data": _picture(question),
                                },
                            },
                            {"type": "text", "text": question.words()},
                        ],
                    }
                ],
            )
        except self._errors.APIStatusError as error:
            raise ServiceDown(f"status {error.status_code}") from None
        except self._errors.APIError as error:  # no connection, no answer in time
            raise ServiceDown(type(error).__name__) from None
        text = None
        if answer.stop_reason == "end_turn":
            text = next((b.text for b in reversed(answer.content) if b.type == "text"), None)
        else:
            log.warning("claude stopped with %s", answer.stop_reason)
        return Reply(text, answer.usage.input_tokens, answer.usage.output_tokens)


def _post(asker: Asker, url: str, headers: dict[str, str], body: dict[str, Any]) -> Any:
    headers = headers | {"Content-Type": "application/json"}
    try:
        status, answer = asker("POST", url, headers, json.dumps(body).encode())
    except ProviderDown as error:
        raise ServiceDown(str(error)) from None
    if status != 200:
        raise ServiceDown(f"status {status}")
    return answer


class OpenAi:
    """https://developers.openai.com/api/docs/guides/structured-outputs"""

    name, title, usual = "openai", "OpenAI", "gpt-6.2-sol"
    grid = None

    def __init__(self, key: str, model: str, asker: Asker | None = None) -> None:
        self.model = model
        self._key = key
        self._ask = asker or partial(ask, timeout=TIMEOUT_S)

    def look(self, question: Question) -> Reply:
        body = {
            "model": self.model,
            "store": False,
            "max_output_tokens": MAX_TOKENS,
            "instructions": INSTRUCTIONS,
            "input": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_image",
                            "image_url": f"data:image/jpeg;base64,{_picture(question)}",
                            "detail": "high",
                        },
                        {"type": "input_text", "text": question.words()},
                    ],
                }
            ],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "second_look",
                    "strict": True,
                    "schema": SCHEMA,
                }
            },
        }
        headers = {"Authorization": f"Bearer {self._key}"}
        answer = _post(self._ask, "https://api.openai.com/v1/responses", headers, body)
        text = None
        if part(answer, "status") == "completed":
            text = _last_text(part(answer, "output"), "message", "output_text")
        else:
            log.warning("openai stopped with %s", part(answer, "incomplete_details", "reason"))
        return Reply(
            text,
            _number(part(answer, "usage", "input_tokens")),
            _number(part(answer, "usage", "output_tokens")),
        )


class Gemini:
    """https://aistudio.google.com/api-reference/interactions-api"""

    name, title, usual = "gemini", "Gemini", "gemini-helium"
    grid = 1000

    def __init__(self, key: str, model: str, asker: Asker | None = None) -> None:
        self.model = model
        self._key = key
        self._ask = asker or partial(ask, timeout=TIMEOUT_S)

    def look(self, question: Question) -> Reply:
        body = {
            "model": self.model,
            "store": False,
            "system_instruction": INSTRUCTIONS,
            "input": [
                {"type": "image", "mime_type": "image/jpeg", "data": _picture(question)},
                {"type": "text", "text": question.words(self.grid)},
            ],
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": SCHEMA,
            },
            "generation_config": {"max_output_tokens": MAX_TOKENS},
        }
        headers = {"x-goog-api-key": self._key, "Api-Revision": "2026-05-20"}
        url = "https://generativelanguage.googleapis.com/v1beta/interactions"
        answer = _post(self._ask, url, headers, body)
        text = None
        if part(answer, "status") == "completed":
            text = _last_text(part(answer, "steps"), "model_output", "text")
        else:
            log.warning("gemini stopped with %s", part(answer, "status"))
        # Thinking is paid like the answer, and is counted apart from it.
        sent = _number(part(answer, "usage", "total_input_tokens"))
        return Reply(text, sent, max(0, _number(part(answer, "usage", "total_tokens")) - sent))


def _last_text(items: Any, kind: str, of: str) -> str | None:
    found = None
    for item in items if isinstance(items, list) else []:
        if part(item, "type") != kind:
            continue
        for piece in part(item, "content") or []:
            if part(piece, "type") == of and isinstance(part(piece, "text"), str):
                found = piece["text"]
    return found
