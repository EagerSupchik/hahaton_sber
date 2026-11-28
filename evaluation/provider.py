"""Instrument the production client without recording auth data or error bodies."""

import socket
import ssl
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request

from app import prompts
from app.gigachat import GigaChatClient, ProviderError, ProviderFormatError


ROLE_BY_PROMPT = {
    getattr(prompts, name): name
    for name in ("ASSESS", "GUIDE", "AUDIT", "VERIFY_COMPLETION")
}
ROLE_BY_PROMPT[prompts.RECOVER_GUIDE] = "GUIDE"


class EvaluationClient(GigaChatClient):
    def __init__(self, settings):
        super().__init__(settings)
        self.requests = []
        self.calls = []
        self.phase = "preflight"

    def _request(self, request):
        if request.full_url == self.settings.auth_url:
            endpoint = "oauth"
        elif request.get_method() == "GET":
            endpoint = "models"
        else:
            endpoint = "chat/completions"
        event = {"endpoint": endpoint, "phase": self.phase}
        started = time.perf_counter()
        try:
            payload = super()._request(request)
            if endpoint == "chat/completions" and isinstance(payload.get("model"), str):
                event["reported_model"] = payload["model"]
            if endpoint == "chat/completions" and self.phase == "tutor":
                choices = payload.get("choices")
                if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                    choice = choices[0]
                    event["finish_reason"] = choice.get("finish_reason")
                    message = choice.get("message")
                    if isinstance(message, dict) and isinstance(message.get("content"), str):
                        event["model_content"] = message["content"][:5000]
            return payload
        except HTTPError as error:
            event.update(error="HTTPError", http_status=error.code)
            error.close()
            raise
        except ProviderError as error:
            event["error"] = type(error).__name__
            cause = error.__context__
            if isinstance(cause, URLError):
                cause = cause.reason
            if isinstance(cause, ssl.SSLCertVerificationError):
                event["network_error"] = "tls_verification"
            elif isinstance(cause, socket.gaierror):
                event["network_error"] = "dns"
            elif isinstance(cause, TimeoutError):
                event["network_error"] = "timeout"
            raise
        finally:
            event["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
            self.requests.append(event)

    def complete_json(self, system, context):
        event = {"role": ROLE_BY_PROMPT.get(system, "EVALUATION_JUDGE"), "phase": self.phase}
        started = time.perf_counter()
        try:
            payload = super().complete_json(system, context)
            event["parsed_output"] = payload
            return payload
        except ProviderError as error:
            event["error"] = type(error).__name__
            raise
        finally:
            event["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
            self.calls.append(event)

    def available_models(self):
        # Use the same OAuth, HTTPS, timeout and CA configuration as completion calls.
        token = self._access_token()
        for attempt in range(2):
            request = Request(
                self.settings.base_url + "/models",
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                method="GET",
            )
            try:
                payload = self._request(request)
                break
            except HTTPError as error:
                if error.code == 401 and attempt == 0:
                    token = self._access_token(force=True, rejected_token=token)
                    continue
                raise ProviderError("Не удалось получить список моделей") from None
        models = payload.get("data")
        if not isinstance(models, list) or not models or any(
            not isinstance(model, dict) or not isinstance(model.get("id"), str)
            for model in models
        ):
            raise ProviderFormatError("Некорректный список моделей")
        return sorted({model["id"] for model in models})
