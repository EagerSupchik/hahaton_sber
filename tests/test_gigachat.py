"""Transport contract tests: HTTP responses are mocked, sockets are never opened."""

import io
import json
import time
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from app import prompts
from app.config import DEFAULT_MODEL, Settings
from app.gigachat import GigaChatClient, ProviderError, ProviderFormatError


def response(data):
    return io.BytesIO(json.dumps(data).encode())


def completion(content='{"question":"Как проверить свой шаг?"}'):
    return response({"choices": [{"finish_reason": "stop", "message": {"content": content}}]})


class GigaChatTests(unittest.TestCase):
    def setUp(self):
        self.client = GigaChatClient(Settings(credentials="test-key"))
        self.client._opener = Mock()

    def token(self):
        return response({"access_token": "test-token", "expires_at": int((time.time() + 1800) * 1000)})

    def test_construction_is_lazy(self):
        self.client._opener.open.assert_not_called()

    def test_auth_payload_and_token_cache(self):
        self.client._opener.open.side_effect = [self.token(), completion(), completion()]
        self.client.complete_json("system", {"student": "данные"})
        self.client.complete_json("system", {"student": "другие данные"})
        calls = self.client._opener.open.call_args_list
        self.assertEqual(len(calls), 3)
        oauth = calls[0].args[0]
        self.assertEqual(oauth.get_header("Authorization"), "Basic test-key")
        self.assertIn(b"scope=GIGACHAT_API_PERS", oauth.data)
        self.assertEqual(calls[1].args[0].full_url, "https://api.giga.chat/v1/chat/completions")

    def test_tutor_prompt_requests_strict_json_schema(self):
        self.client._opener.open.side_effect = [self.token(), completion()]
        self.client.complete_json(prompts.GUIDE, {"task": "условие"})
        request = self.client._opener.open.call_args.args[0]
        format_ = json.loads(request.data)["response_format"]
        self.assertTrue(format_["strict"])
        self.assertEqual(format_["type"], "json_schema")
        self.assertEqual(format_["schema"]["required"], ["explanation", "question"])
        self.assertFalse(format_["schema"]["additionalProperties"])

    def test_legacy_model_is_migrated_only_for_official_endpoint(self):
        with patch("app.config.load_env"), patch.dict("os.environ", {"GIGACHAT_MODEL": "GigaChat"}, clear=True):
            self.assertEqual(Settings.from_env().model, DEFAULT_MODEL)
            with patch.dict("os.environ", {"GIGACHAT_BASE_URL": "https://proxy.example/v1"}):
                self.assertEqual(Settings.from_env().model, "GigaChat")

    def test_unauthorized_completion_refreshes_token_only_once(self):
        self.client._opener.open.side_effect = [self.token(), HTTPError("mock", 401, "Unauthorized", {}, None), self.token(), completion()]
        self.client.complete_json("system", {})
        self.assertEqual(self.client._opener.open.call_count, 4)

    def test_invalid_json_is_never_returned_as_question(self):
        self.client._opener.open.side_effect = [self.token(), completion("answer outside JSON")]
        with self.assertRaises(ProviderFormatError):
            self.client.complete_json("system", {})

    def test_tutor_accepts_plain_text_question_from_provider(self):
        text = "Понятно. Какую часть дроби можно проверить отдельно?"
        self.client._opener.open.side_effect = [self.token(), completion(text), completion(text)]
        self.assertEqual(self.client.complete_json(prompts.GUIDE, {}), {"question": text})
        with self.assertRaises(ProviderFormatError):
            self.client.complete_json(prompts.ASSESS, {})

    def test_recovery_accepts_a_plain_text_hint_without_question_mark(self):
        text = "Проверь, что можно узнать о дроби рядом с точкой."
        self.client._opener.open.side_effect = [self.token(), completion(text)]
        reply = self.client.complete_json(prompts.RECOVER_GUIDE, {})
        self.assertEqual(reply, {"explanation": text, "question": ""})

    def test_network_failure_is_sanitized(self):
        self.client._opener.open.side_effect = URLError("secret token test-key")
        with self.assertRaises(ProviderError) as caught:
            self.client.complete_json("system", {})
        self.assertNotIn("test-key", str(caught.exception))

    def test_missing_credentials_never_opens_connection(self):
        self.client = GigaChatClient(Settings())
        self.client._opener = Mock()
        with self.assertRaises(ProviderError):
            self.client.complete_json("system", {})
        self.client._opener.open.assert_not_called()

    def test_plain_http_and_nonlocal_bind_are_rejected(self):
        with self.assertRaises(ValueError):
            Settings(base_url="http://insecure")
        with self.assertRaises(ValueError):
            Settings(host="0.0.0.0")


if __name__ == "__main__":
    unittest.main()

