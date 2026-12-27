from __future__ import annotations

import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import httpx

from backend.app.services.chat_config import ChatSettings
from backend.app.services.chat_provider import (
    OllamaNativeProvider,
    OpenAIResponsesProvider,
    ProviderInvalidResponse,
    ProviderTimedOut,
    create_chat_provider,
    diagnose_provider,
)


def settings(provider="openai", base_url=None, api_key="test-key"):
    return ChatSettings(provider, "test-model", api_key, base_url, 10, 500, 10, 8000, 10)


class _FakeAsyncOpenAI:
    def __init__(self, *, responses=None, chat_chunks=None, models=None, **options):
        self.options = options
        self.response_request = None
        self.chat_request = None
        self.responses_events = responses or []
        self.chat_chunks = chat_chunks or []
        self.model_data = models if models is not None else [SimpleNamespace(id="test-model")]
        self.models = SimpleNamespace(list=self._list_models)
        self.responses = SimpleNamespace(create=self._create_response)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create_chat))

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def _list_models(self):
        return SimpleNamespace(data=self.model_data)

    async def _create_response(self, **kwargs):
        self.response_request = kwargs

        async def events():
            for event in self.responses_events:
                yield event

        return events()

    async def _create_chat(self, **kwargs):
        self.chat_request = kwargs

        async def chunks():
            for chunk in self.chat_chunks:
                yield chunk

        return chunks()


class ChatProviderTests(unittest.TestCase):
    def test_diagnostics_without_credentials_do_not_claim_connectivity_was_checked(self):
        result = asyncio.run(diagnose_provider(settings(api_key=""), test_generation=True))
        self.assertFalse(result["configured"])
        self.assertFalse(result["connectivity_checked"])
        self.assertEqual(result["error_code"], "missing_credentials")
        self.assertEqual(result["test_generation"], "not_requested")

    def test_openai_responses_adapter_streams_with_storage_disabled(self):
        instance = _FakeAsyncOpenAI(responses=[
            SimpleNamespace(type="response.output_text.delta", delta="A test answer."),
            SimpleNamespace(type="response.completed"),
        ])

        def factory(**options):
            instance.options = options
            return instance

        provider = OpenAIResponsesProvider(settings())
        with patch("openai.AsyncOpenAI", side_effect=factory):
            events = asyncio.run(self._collect(provider.stream_response(
                instructions="test",
                input_items=[{"role": "user", "content": "hi"}],
                tools=[],
            )))

        self.assertEqual(events, [{"type": "delta", "text": "A test answer."}, {"type": "complete"}])
        self.assertFalse(instance.response_request["store"])
        self.assertTrue(instance.response_request["stream"])
        self.assertEqual(instance.options["api_key"], "test-key")
        self.assertEqual(instance.options["max_retries"], 0)

    def test_ollama_chat_completions_adapter_streams_without_remote_credentials(self):
        instance = _FakeAsyncOpenAI(chat_chunks=[
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="Local answer.", tool_calls=[]))]),
        ])

        def factory(**options):
            instance.options = options
            return instance

        local = settings("ollama", "http://127.0.0.1:11434/v1", "ollama-local")
        provider = OpenAIResponsesProvider(local)
        with patch("openai.AsyncOpenAI", side_effect=factory):
            events = asyncio.run(self._collect(provider.stream_response(
                instructions="test",
                input_items=[{"role": "user", "content": "hi"}],
                tools=[],
            )))

        self.assertEqual(events, [{"type": "delta", "text": "Local answer."}, {"type": "complete"}])
        self.assertEqual(instance.options["base_url"], "http://127.0.0.1:11434/v1")
        self.assertTrue(instance.chat_request["stream"])
        self.assertEqual(instance.chat_request["messages"][-1]["content"], "hi")

    def test_default_ollama_provider_uses_native_local_api_without_openai_sdk(self):
        request_payloads = []

        async def handler(request):
            request_payloads.append((str(request.url), json.loads(request.content)))
            return httpx.Response(200, content=(
                '{"message":{"role":"assistant","content":"Local answer."},"done":false}\n'
                '{"message":{"role":"assistant","content":""},"done":true}\n'
            ), headers={"content-type": "application/x-ndjson"})

        real_async_client = httpx.AsyncClient

        def client_factory(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            return real_async_client(*args, **kwargs)

        local = settings("ollama", "http://127.0.0.1:11434", "ollama-local")
        provider = create_chat_provider(local)
        self.assertIsInstance(provider, OllamaNativeProvider)
        with patch("backend.app.services.chat_provider.httpx.AsyncClient", side_effect=client_factory):
            events = asyncio.run(self._collect(provider.stream_response(
                instructions="friendly",
                input_items=[{"role": "user", "content": "hi"}],
                tools=[],
            )))
        self.assertEqual(events, [{"type": "delta", "text": "Local answer."}, {"type": "complete"}])
        self.assertEqual(request_payloads[0][0], "http://127.0.0.1:11434/api/chat")
        self.assertEqual(request_payloads[0][1]["model"], "test-model")
        self.assertEqual(request_payloads[0][1]["messages"][-1]["content"], "hi")

    def test_ollama_native_diagnostic_checks_model_tags_locally(self):
        async def handler(request):
            self.assertEqual(str(request.url), "http://127.0.0.1:11434/api/tags")
            return httpx.Response(200, json={"models": [{"name": "test-model"}]})

        real_async_client = httpx.AsyncClient

        def client_factory(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            return real_async_client(*args, **kwargs)

        with patch("backend.app.services.chat_provider.httpx.AsyncClient", side_effect=client_factory):
            result = asyncio.run(diagnose_provider(settings("ollama", "http://127.0.0.1:11434", "local")))
        self.assertTrue(result["connectivity_checked"])
        self.assertEqual(result["connectivity"], "available")
        self.assertTrue(result["model_available"])
        self.assertFalse(result["external_provider"])

    def test_ollama_diagnostic_marks_connection_errors_as_checked(self):
        async def handler(request):
            raise httpx.ConnectError("offline", request=request)

        result = self._diagnose_ollama(handler)
        self.assertTrue(result["connectivity_checked"])
        self.assertEqual(result["connectivity"], "failed")
        self.assertEqual(result["error_code"], "provider_unavailable")

    def test_ollama_diagnostic_reports_timeout_after_checking_connectivity(self):
        async def handler(request):
            raise httpx.ReadTimeout("slow local response", request=request)

        result = self._diagnose_ollama(handler)
        self.assertTrue(result["connectivity_checked"])
        self.assertEqual(result["connectivity"], "failed")
        self.assertEqual(result["error_code"], "timeout")

    def test_ollama_diagnostic_distinguishes_missing_model_and_invalid_response(self):
        async def missing_model(_request):
            return httpx.Response(200, json={"models": []})

        missing = self._diagnose_ollama(missing_model)
        self.assertTrue(missing["connectivity_checked"])
        self.assertEqual(missing["connectivity"], "available")
        self.assertFalse(missing["model_available"])
        self.assertEqual(missing["error_code"], "model_not_found")

        async def malformed_shape(_request):
            return httpx.Response(200, json={"models": "not-a-list"})

        invalid_shape = self._diagnose_ollama(malformed_shape)
        self.assertEqual(invalid_shape["connectivity"], "failed")
        self.assertEqual(invalid_shape["error_code"], "invalid_response")

        async def malformed_json(_request):
            return httpx.Response(200, content=b"{not-json")

        invalid_json = self._diagnose_ollama(malformed_json)
        self.assertEqual(invalid_json["connectivity"], "failed")
        self.assertEqual(invalid_json["error_code"], "invalid_response")

    def test_ollama_generation_failure_preserves_successful_connectivity(self):
        async def handler(_request):
            return httpx.Response(200, json={"models": [{"name": "test-model"}]})

        class FailingProvider:
            async def stream_response(self, **_kwargs):
                raise ProviderTimedOut("The local inference request timed out.")
                yield  # Make this an async generator for the provider protocol.

        real_async_client = httpx.AsyncClient

        def client_factory(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            return real_async_client(*args, **kwargs)

        with patch("backend.app.services.chat_provider.httpx.AsyncClient", side_effect=client_factory), patch(
            "backend.app.services.chat_provider.create_chat_provider", return_value=FailingProvider()
        ):
            result = asyncio.run(diagnose_provider(
                settings("ollama", "http://127.0.0.1:11434", "local"), test_generation=True
            ))

        self.assertTrue(result["connectivity_checked"])
        self.assertEqual(result["connectivity"], "available")
        self.assertTrue(result["model_available"])
        self.assertEqual(result["test_generation"], "failed")
        self.assertEqual(result["error_code"], "timeout")

    def test_diagnostics_check_model_and_optional_generation_without_case_data(self):
        instance = _FakeAsyncOpenAI()
        calls = []

        def factory(**options):
            instance.options = options
            return instance

        class FakeProvider:
            async def stream_response(self, **kwargs):
                calls.append(kwargs)
                yield {"type": "delta", "text": "OK"}
                yield {"type": "complete"}

        async def run():
            with patch("openai.AsyncOpenAI", side_effect=factory), patch(
                "backend.app.services.chat_provider.create_chat_provider", return_value=FakeProvider()
            ):
                return await diagnose_provider(settings(), test_generation=True)

        result = asyncio.run(run())
        self.assertEqual(result["connectivity"], "available")
        self.assertTrue(result["model_available"])
        self.assertEqual(result["test_generation"], "succeeded")
        self.assertEqual(calls[0]["input_items"], [{"role": "user", "content": "Reply with OK."}])
        self.assertNotIn("test-key", str(result))

    def test_openai_generation_failure_preserves_successful_connectivity(self):
        class FailingProvider:
            async def stream_response(self, **_kwargs):
                raise ProviderInvalidResponse("No response text.")
                yield

        with patch("openai.AsyncOpenAI", side_effect=lambda **options: _FakeAsyncOpenAI(**options)), patch(
            "backend.app.services.chat_provider.create_chat_provider", return_value=FailingProvider()
        ):
            result = asyncio.run(diagnose_provider(settings(), test_generation=True))

        self.assertTrue(result["connectivity_checked"])
        self.assertEqual(result["connectivity"], "available")
        self.assertTrue(result["model_available"])
        self.assertEqual(result["test_generation"], "failed")
        self.assertEqual(result["error_code"], "invalid_response")

    @staticmethod
    def _diagnose_ollama(handler):
        real_async_client = httpx.AsyncClient

        def client_factory(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            return real_async_client(*args, **kwargs)

        with patch("backend.app.services.chat_provider.httpx.AsyncClient", side_effect=client_factory):
            return asyncio.run(diagnose_provider(settings("ollama", "http://127.0.0.1:11434", "local")))

    @staticmethod
    async def _collect(events):
        return [event async for event in events]


if __name__ == "__main__":
    unittest.main()
