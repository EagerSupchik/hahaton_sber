"""Lazy GigaChat REST client. Constructing the client never connects to the API."""

import json
import socket
import ssl
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener
from uuid import uuid4

from app.config import DEFAULT_BASE_URL, Settings
from app.prompts import GUIDE, RECOVER_GUIDE, RESPONSE_FIELDS


class ProviderError(Exception):
    """A sanitized error safe to show through the API."""


class ProviderFormatError(ProviderError):
    pass


class NoRedirect(HTTPRedirectHandler):
    # Never forward authorization headers to an unexpected redirect destination.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GigaChatClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        context = ssl.create_default_context(cafile=settings.ca_bundle)
        self._opener = build_opener(NoRedirect(), HTTPSHandler(context=context))
        self._token = ""
        self._expires_at = 0.0
        self._lock = threading.Lock()

    def _request(self, request: Request) -> dict:
        try:
            with self._opener.open(request, timeout=self.settings.timeout) as response:
                raw = response.read(1_048_577)
            if len(raw) > 1_048_576:
                raise ProviderFormatError("Слишком большой ответ модели")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("Expected object")
            return data
        except HTTPError:
            # Response bodies can contain provider internals. Do not forward or log them.
            raise
        except (URLError, TimeoutError, socket.timeout, OSError):
            raise ProviderError("GigaChat временно недоступен; попробуйте повторить сообщение") from None
        except (ValueError, UnicodeDecodeError):
            raise ProviderFormatError("GigaChat вернул некорректные данные") from None

    def _access_token(self, force: bool = False, rejected_token: str = "") -> str:
        with self._lock:
            if force and self._token and self._token != rejected_token:
                return self._token
            if not force and self._token and time.time() < self._expires_at - 30:
                return self._token
            if not self.settings.credentials:
                raise ProviderError("Укажите GIGACHAT_CREDENTIALS в .env")
            credentials = self.settings.credentials.removeprefix("Basic ")
            request = Request(
                self.settings.auth_url,
                data=urlencode({"scope": self.settings.scope}).encode(),
                headers={"Authorization": f"Basic {credentials}", "RqUID": str(uuid4()),
                         "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
                method="POST",
            )
            try:
                payload = self._request(request)
            except HTTPError:
                raise ProviderError("Не удалось авторизоваться в GigaChat; проверьте настройки") from None
            token, expires = payload.get("access_token"), payload.get("expires_at")
            if not isinstance(token, str) or not token or isinstance(expires, bool) or not isinstance(expires, (int, float)):
                raise ProviderFormatError("Некорректный ответ авторизации GigaChat")
            # The provider returns expiry as a Unix timestamp in milliseconds.
            self._expires_at = expires / 1000 if expires > 10_000_000_000 else expires
            self._token = token
            return token

    def complete_json(self, system: str, context: dict) -> dict:
        data = {
            "model": self.settings.model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": json.dumps(context, ensure_ascii=False)}],
            "temperature": 0.15,
            "max_tokens": 1200,
            "stream": False,
        }
        fields = RESPONSE_FIELDS.get(system)
        if fields and self.settings.base_url == DEFAULT_BASE_URL:
            data["response_format"] = {
                "type": "json_schema",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {name: {"type": schema} if isinstance(schema, str) else schema for name, schema in fields.items()},
                    "required": list(fields),
                    "additionalProperties": False,
                },
            }
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        token = self._access_token()
        for attempt in range(2):
            request = Request(self.settings.base_url + "/chat/completions", data=body,
                              headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST")
            try:
                payload = self._request(request)
                break
            except HTTPError as error:
                if error.code == 401 and attempt == 0:
                    token = self._access_token(force=True, rejected_token=token)
                    continue
                raise ProviderError("GigaChat отклонил запрос; попробуйте позже или проверьте настройки") from None
        try:
            choice = payload["choices"][0]
            if choice.get("finish_reason") not in {None, "stop"}:
                raise ValueError("Truncated or filtered response")
            content = choice["message"]["content"].strip()
            if content.startswith("```json") and content.endswith("```"):
                content = content[7:-3].strip()
            try:
                data = json.loads(content)
            except json.JSONDecodeError:
                if content and not content.startswith(("{", "[", "```")):
                    if system in {GUIDE, RECOVER_GUIDE} and content.endswith("?"):
                        return {"question": content}
                    if system == RECOVER_GUIDE:
                        return {"explanation": content, "question": ""}
                raise
            if not isinstance(data, dict):
                raise ValueError("Expected JSON object")
            return data
        except (KeyError, IndexError, TypeError, AttributeError, ValueError):
            raise ProviderFormatError("Модель вернула ответ вне ожидаемого формата") from None

