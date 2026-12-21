import unittest
from unittest.mock import patch

from core.config import VektoConfig
from core.providers import _validate_api_base, stream_llm_response


class FakeResponse:
    def __init__(self, lines):
        self.lines = lines
        self.raised = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def raise_for_status(self):
        self.raised = True

    def iter_lines(self):
        return iter(self.lines)


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.request = None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def stream(self, *args, **kwargs):
        self.request = (args, kwargs)
        return self.response


class ProviderTests(unittest.TestCase):
    def test_openai_compatible_stream_yields_text_chunks(self):
        config = VektoConfig(
            provider="openai-compatible",
            openai_compatible_api_key="test-key",
            openai_compatible_model="test-model",
            openai_compatible_base_url="https://models.example/v1",
        )
        response = FakeResponse([
            'data: {"choices":[{"delta":{"content":"Hello "}}]}',
            'data: {"choices":[{"delta":{"content":"world"}}]}',
            "data: [DONE]",
        ])
        client = FakeClient(response)
        with patch("core.providers.load_config", return_value=config), patch(
            "core.providers.httpx.Client", return_value=client
        ):
            result = list(stream_llm_response("system", "prompt"))

        self.assertEqual(result, ["Hello ", "world"])
        self.assertEqual(client.request[0], ("POST", "https://models.example/v1/chat/completions"))
        self.assertEqual(client.request[1]["json"]["model"], "test-model")
        self.assertTrue(client.request[1]["json"]["stream"])
        self.assertTrue(response.raised)

    def test_local_openai_compatible_provider_needs_no_api_key(self):
        config = VektoConfig(
            provider="ollama",
            ollama_model="qwen2.5:7b",
            ollama_base_url="http://127.0.0.1:11434/v1",
        )
        response = FakeResponse(["data: [DONE]"])
        client = FakeClient(response)
        with patch("core.providers.load_config", return_value=config), patch(
            "core.providers.httpx.Client", return_value=client
        ):
            self.assertEqual(list(stream_llm_response("system", "prompt")), [])
        self.assertNotIn("Authorization", client.request[1]["headers"])

    def test_remote_plain_http_provider_endpoint_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "must use HTTPS"):
            _validate_api_base("http://models.example/v1")


if __name__ == "__main__":
    unittest.main()
