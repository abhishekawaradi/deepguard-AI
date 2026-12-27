"""Small provider interface and official asynchronous OpenAI SDK adapter."""

from __future__ import annotations

import json
from uuid import uuid4
from collections.abc import AsyncIterator
from typing import Any, Protocol
from urllib.parse import urlsplit, urlunsplit

import httpx

from backend.app.services.chat_config import ChatSettings


class ProviderError(RuntimeError):
    """Safe, user-facing provider failure category."""

    code = "provider_error"


class ProviderUnavailable(ProviderError):
    code = "provider_unavailable"


class ProviderAuthenticationFailed(ProviderError):
    code = "authentication_failed"


class ProviderRateLimited(ProviderError):
    code = "rate_limited"


class ProviderQuotaExceeded(ProviderError):
    code = "quota_exceeded"


class ProviderTimedOut(ProviderError):
    code = "timeout"


class ProviderInvalidResponse(ProviderError):
    code = "invalid_response"


class ProviderModelNotFound(ProviderError):
    code = "model_not_found"


class ProviderInvalidRequest(ProviderError):
    code = "invalid_request"


class ChatProvider(Protocol):
    async def stream_response(
        self,
        *,
        instructions: str,
        input_items: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> AsyncIterator[dict[str, Any]]: ...


def _plain_item(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump(exclude_none=True)
    return {}


def _ollama_root(base_url: str | None) -> str:
    """Normalize either Ollama's native base URL or its legacy /v1 URL."""
    if not base_url:
        return "http://127.0.0.1:11434"
    parts = urlsplit(base_url.rstrip("/"))
    path = parts.path[:-3] if parts.path.endswith("/v1") else parts.path
    return urlunsplit((parts.scheme, parts.netloc, path.rstrip("/"), "", "")).rstrip("/")


class OllamaNativeProvider:
    """Streams chat directly from Ollama's local native HTTP API (no cloud SDK)."""

    def __init__(self, settings: ChatSettings):
        self.settings = settings

    async def stream_response(
        self,
        *,
        instructions: str,
        input_items: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> AsyncIterator[dict[str, Any]]:
        if not self.settings.configured:
            raise ProviderUnavailable("Local AI configuration is incomplete.")
        messages: list[dict[str, Any]] = [{"role": "system", "content": instructions}]
        tool_names: dict[str, str] = {}
        for item in input_items:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "function_call_output":
                call_id = str(item.get("call_id", ""))
                messages.append({
                    "role": "tool",
                    "tool_name": tool_names.get(call_id, "authorized_lookup"),
                    "content": str(item.get("output", "")),
                })
            elif item.get("type") == "function_call":
                call_id = str(item.get("call_id", "")) or f"call_{uuid4().hex}"
                name = str(item.get("name", ""))
                tool_names[call_id] = name
                messages.append({
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"function": {"name": name, "arguments": _json_object(item.get("arguments"))}}],
                })
            elif item.get("role") in {"user", "assistant"}:
                message: dict[str, Any] = {"role": item["role"], "content": item.get("content") or ""}
                if isinstance(item.get("tool_calls"), list):
                    local_calls = []
                    for call in item["tool_calls"]:
                        if not isinstance(call, dict):
                            continue
                        function = call.get("function") if isinstance(call.get("function"), dict) else {}
                        call_id = str(call.get("id") or f"call_{uuid4().hex}")
                        name = str(function.get("name", ""))
                        tool_names[call_id] = name
                        local_calls.append({"type": "function", "function": {
                            "index": len(local_calls),
                            "name": name,
                            "arguments": _json_object(function.get("arguments")),
                        }})
                    if local_calls:
                        message["tool_calls"] = local_calls
                messages.append(message)

        native_tools = []
        for tool in tools:
            if tool.get("type") != "function":
                continue
            if "function" in tool and isinstance(tool["function"], dict):
                native_tools.append(tool)
            else:
                native_tools.append({"type": "function", "function": {key: value for key, value in tool.items() if key != "type"}})

        url = f"{_ollama_root(self.settings.base_url)}/api/chat"
        calls: dict[int, dict[str, Any]] = {}
        try:
            async with httpx.AsyncClient(timeout=self.settings.timeout_seconds) as client:
                async with client.stream("POST", url, json={
                    "model": self.settings.model,
                    "messages": messages,
                    "tools": native_tools or None,
                    "stream": True,
                    "options": {"num_predict": self.settings.max_output_tokens},
                }) as response:
                    if response.status_code == 404:
                        raise ProviderModelNotFound("The configured Ollama model is not installed locally.")
                    if response.status_code in {401, 403}:
                        raise ProviderAuthenticationFailed("The local Ollama endpoint rejected the request.")
                    if response.status_code == 429:
                        raise ProviderRateLimited("The local inference runtime is busy. Retry shortly.")
                    if response.status_code >= 400:
                        raise ProviderUnavailable("The local Ollama runtime rejected the request.")
                    async for line in response.aiter_lines():
                        if not line:
                            continue
                        try:
                            payload = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        message = payload.get("message") if isinstance(payload, dict) else None
                        if not isinstance(message, dict):
                            continue
                        content = message.get("content")
                        if isinstance(content, str) and content:
                            yield {"type": "delta", "text": content}
                        for index, call in enumerate(message.get("tool_calls") or []):
                            if not isinstance(call, dict):
                                continue
                            function = call.get("function") if isinstance(call.get("function"), dict) else {}
                            current = calls.setdefault(index, {
                                "id": f"call_{uuid4().hex}",
                                "type": "function",
                                "function": {"index": index, "name": "", "arguments": ""},
                            })
                            name = function.get("name")
                            if isinstance(name, str):
                                current["function"]["name"] = name
                            arguments = function.get("arguments")
                            if isinstance(arguments, dict):
                                current["function"]["arguments"] = json.dumps(arguments, ensure_ascii=False)
                            elif isinstance(arguments, str):
                                current["function"]["arguments"] += arguments
        except httpx.TimeoutException as exc:
            raise ProviderTimedOut("The local model did not respond before the request timed out.") from exc
        except httpx.ConnectError as exc:
            raise ProviderUnavailable("Ollama is not running at the configured local endpoint.") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailable("The local Ollama request could not be completed.") from exc

        if calls:
            tool_item = {"role": "assistant", "content": "", "tool_calls": list(calls.values())}
            for index, call in enumerate(calls.values()):
                yield {
                    "type": "tool_call",
                    "call_id": str(call["id"]),
                    "name": str(call["function"]["name"]),
                    "arguments": str(call["function"]["arguments"]),
                    "item": tool_item if index == 0 else None,
                }
        yield {"type": "complete"}


def _json_object(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


class OpenAIResponsesProvider:
    """Uses the official async SDK; only normalized events cross the interface."""

    def __init__(self, settings: ChatSettings):
        self.settings = settings

    async def stream_response(
        self,
        *,
        instructions: str,
        input_items: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> AsyncIterator[dict[str, Any]]:
        if not self.settings.configured:
            raise ProviderUnavailable("AI generation is not configured on this server.")
        if self.settings.provider == "openai-compatible" and not self.settings.base_url:
            raise ProviderUnavailable("The configured compatible provider has no base URL.")
        if self.settings.provider not in {"openai", "openai-compatible", "ollama"}:
            raise ProviderUnavailable("The configured AI provider is not supported by this installation.")

        try:
            from openai import (
                APIConnectionError,
                APIError,
                APIStatusError,
                APITimeoutError,
                AsyncOpenAI,
                AuthenticationError,
                RateLimitError,
            )
        except ImportError as exc:
            raise ProviderUnavailable("The AI provider SDK is not installed on this server.") from exc

        client_options: dict[str, Any] = {
            "api_key": self.settings.api_key,
            "timeout": self.settings.timeout_seconds,
            "max_retries": 0,
        }
        if self.settings.base_url:
            client_options["base_url"] = self.settings.base_url

        emitted_tool_calls: set[str] = set()
        arguments_by_item: dict[str, str] = {}
        completed = False
        try:
            async with AsyncOpenAI(**client_options) as client:
                if self.settings.provider in {"ollama", "openai-compatible"}:
                    async for event in self._stream_chat_completions(client, instructions, input_items, tools):
                        yield event
                    completed = True
                    yield {"type": "complete"}
                    return

                stream = await client.responses.create(
                    model=self.settings.model,
                    instructions=instructions,
                    input=input_items,
                    tools=tools,
                    max_output_tokens=self.settings.max_output_tokens,
                    stream=True,
                    store=False,
                )
                async for event in stream:
                    event_type = getattr(event, "type", "")
                    if event_type in {"response.output_text.delta", "response.refusal.delta"}:
                        delta = getattr(event, "delta", "")
                        if isinstance(delta, str) and delta:
                            yield {"type": "delta", "text": delta}
                    elif event_type == "response.output_item.added":
                        item = _plain_item(getattr(event, "item", None))
                        if item.get("type") == "function_call":
                            arguments_by_item[str(item.get("id") or "")] = str(item.get("arguments") or "")
                    elif event_type == "response.function_call_arguments.delta":
                        item_id = str(getattr(event, "item_id", ""))
                        arguments_by_item[item_id] = arguments_by_item.get(item_id, "") + str(getattr(event, "delta", ""))
                    elif event_type == "response.function_call_arguments.done":
                        item_id = str(getattr(event, "item_id", ""))
                        arguments_by_item[item_id] = str(getattr(event, "arguments", arguments_by_item.get(item_id, "")))
                    elif event_type == "response.output_item.done":
                        item = _plain_item(getattr(event, "item", None))
                        if item.get("type") != "function_call":
                            continue
                        item_id = str(item.get("id") or "")
                        call_id = str(item.get("call_id") or "")
                        if not call_id or call_id in emitted_tool_calls:
                            continue
                        emitted_tool_calls.add(call_id)
                        arguments = str(item.get("arguments") or arguments_by_item.get(item_id, ""))
                        item["arguments"] = arguments
                        yield {
                            "type": "tool_call",
                            "call_id": call_id,
                            "name": str(item.get("name") or ""),
                            "arguments": arguments,
                            "item": item,
                        }
                    elif event_type == "response.completed":
                        completed = True
                    elif event_type in {"error", "response.failed", "response.incomplete"}:
                        raise ProviderInvalidResponse("The AI provider could not complete this response.")
        except AuthenticationError as exc:
            raise ProviderAuthenticationFailed("The AI provider rejected the server credentials.") from exc
        except RateLimitError as exc:
            if _is_quota_error(exc):
                raise ProviderQuotaExceeded("The AI provider account has no available quota or billing capacity.") from exc
            raise ProviderRateLimited("The AI provider is rate limiting requests. Retry shortly.") from exc
        except APITimeoutError as exc:
            raise ProviderTimedOut("The AI provider did not respond before the request timed out.") from exc
        except APIConnectionError as exc:
            raise ProviderUnavailable("The AI provider is currently unreachable.") from exc
        except APIStatusError as exc:
            if exc.status_code == 404:
                raise ProviderModelNotFound("The configured AI model or provider endpoint was not found.") from exc
            if exc.status_code == 400:
                raise ProviderInvalidRequest("The provider rejected this model or request configuration.") from exc
            raise ProviderUnavailable("The AI provider returned an unexpected service error.") from exc
        except APIError as exc:
            raise ProviderUnavailable("The AI provider could not complete this request.") from exc

        if not completed:
            raise ProviderInvalidResponse("The AI provider ended the response without a completion event.")
        yield {"type": "complete"}

    async def _stream_chat_completions(self, client, instructions, input_items, tools):
        messages: list[dict[str, Any]] = [{"role": "system", "content": instructions}]
        for item in input_items:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "function_call_output":
                messages.append({
                    "role": "tool",
                    "tool_call_id": item.get("call_id", ""),
                    "content": str(item.get("output", "")),
                })
            elif item.get("type") == "function_call":
                # Kept for contexts produced by the Responses provider.
                messages.append({
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": item.get("call_id", ""),
                        "type": "function",
                        "function": {"name": item.get("name", ""), "arguments": item.get("arguments", "{}")},
                    }],
                })
            elif item.get("role") in {"user", "assistant"}:
                message = {"role": item["role"], "content": item.get("content", "")}
                if item.get("tool_calls"):
                    message["tool_calls"] = item["tool_calls"]
                messages.append(message)

        chat_tools = [
            {"type": "function", "function": {key: value for key, value in tool.items() if key != "type"}}
            for tool in tools
            if tool.get("type") == "function"
        ]
        stream = await client.chat.completions.create(
            model=self.settings.model,
            messages=messages,
            tools=chat_tools or None,
            max_tokens=self.settings.max_output_tokens,
            stream=True,
        )
        tool_calls: dict[int, dict[str, Any]] = {}
        async for chunk in stream:
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue
            choice = choices[0]
            delta = getattr(choice, "delta", None)
            content = getattr(delta, "content", None)
            if isinstance(content, str) and content:
                yield {"type": "delta", "text": content}
            for call in getattr(delta, "tool_calls", None) or []:
                index = int(getattr(call, "index", 0))
                current = tool_calls.setdefault(index, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                call_id = getattr(call, "id", None)
                function = getattr(call, "function", None)
                if call_id:
                    current["id"] = call_id
                name = getattr(function, "name", None)
                arguments = getattr(function, "arguments", None)
                if name:
                    current["function"]["name"] += name
                if arguments:
                    current["function"]["arguments"] += arguments

        if tool_calls:
            messages_item = {"role": "assistant", "content": None, "tool_calls": list(tool_calls.values())}
            for index, call in enumerate(tool_calls.values()):
                yield {
                    "type": "tool_call",
                    "call_id": str(call["id"]),
                    "name": str(call["function"]["name"]),
                    "arguments": str(call["function"]["arguments"]),
                    "item": messages_item if index == 0 else None,
                }


def _is_quota_error(exc: Exception) -> bool:
    body = getattr(exc, "body", None)
    if not isinstance(body, dict):
        return False
    error = body.get("error") if isinstance(body.get("error"), dict) else body
    code = str(error.get("code", "")).casefold()
    error_type = str(error.get("type", "")).casefold()
    return code in {"insufficient_quota", "billing_hard_limit_reached"} or "quota" in error_type


def create_chat_provider(settings: ChatSettings) -> ChatProvider:
    """Provider factory kept separate so additional backends can be added cleanly."""
    if settings.provider == "ollama":
        return OllamaNativeProvider(settings)
    return OpenAIResponsesProvider(settings)


async def diagnose_provider(settings: ChatSettings, *, test_generation: bool = False) -> dict[str, Any]:
    """Check provider reachability only when explicitly requested; never return secrets."""
    summary: dict[str, Any] = {
        "provider": settings.provider,
        "model": settings.model,
        "configured": settings.configured,
        "external_provider": settings.external_provider,
        "sdk_installed": False,
        "connectivity_checked": False,
        "connectivity": "not_checked",
        "model_available": None,
        "test_generation_requested": test_generation,
        "test_generation": "not_requested",
        "error_code": None,
        "message": "",
    }
    if not settings.configured:
        code = settings.config_error or "not_configured"
        messages = {
            "missing_credentials": "Provider credentials are missing. Set DEEPGUARD_AI_API_KEY in the backend environment or private .env file.",
            "missing_endpoint": "Set DEEPGUARD_AI_BASE_URL for the compatible provider.",
            "invalid_local_endpoint": "The Ollama provider is restricted to a loopback endpoint on this machine.",
            "missing_model": "Set DEEPGUARD_AI_MODEL to a model name available from the configured provider.",
            "unsupported_provider": "The configured AI provider is not supported.",
        }
        summary.update(connectivity="not_configured", error_code=code, message=messages.get(code, "Provider settings are incomplete."))
        return summary
    if settings.provider == "ollama":
        generation_attempted = False

        def mark_local_failure(code: str, message: str) -> None:
            if generation_attempted and summary["connectivity"] == "available":
                summary.update(test_generation="failed", error_code=code, message=message)
            else:
                summary.update(connectivity="failed", error_code=code, message=message)

        try:
            async with httpx.AsyncClient(timeout=settings.timeout_seconds) as client:
                summary["connectivity_checked"] = True
                response = await client.get(f"{_ollama_root(settings.base_url)}/api/tags")
            if response.status_code >= 400:
                if response.status_code == 404:
                    summary.update(connectivity="failed", error_code="provider_unavailable", message="The local Ollama API endpoint was not found.")
                else:
                    summary.update(connectivity="failed", error_code="provider_error", message="The local Ollama runtime returned an error.")
                return summary
            try:
                payload = response.json()
            except json.JSONDecodeError:
                mark_local_failure("invalid_response", "The local Ollama runtime returned malformed JSON for its model list.")
                return summary
            if not isinstance(payload, dict) or not isinstance(payload.get("models"), list):
                mark_local_failure("invalid_response", "The local Ollama runtime returned an unexpected model-list response.")
                return summary
            models = payload["models"]
            model_names = {
                str(item.get("name") or item.get("model") or "")
                for item in models if isinstance(item, dict)
            }
            summary["connectivity"] = "available"
            summary["model_available"] = settings.model in model_names
            if not summary["model_available"]:
                summary.update(error_code="model_not_found", message=f"Ollama is running locally, but model {settings.model} is not installed. Run `ollama pull {settings.model}` after reviewing its size and license.")
                return summary
            if test_generation:
                generation_attempted = True
                fragments: list[str] = []
                async for event in create_chat_provider(settings).stream_response(
                    instructions="For this local provider check only, reply with the single word OK.",
                    input_items=[{"role": "user", "content": "Reply with OK."}],
                    tools=[],
                ):
                    if event.get("type") == "delta":
                        fragments.append(str(event.get("text", "")))
                if not "".join(fragments).strip():
                    raise ProviderInvalidResponse("The local model returned no text.")
                summary["test_generation"] = "succeeded"
                summary["message"] = "Local Ollama connectivity and a small model response both succeeded."
            else:
                summary["message"] = "The local Ollama runtime and configured model are available."
            return summary
        except httpx.TimeoutException:
            mark_local_failure("timeout", "The local Ollama runtime did not respond before the timeout.")
        except httpx.ConnectError:
            mark_local_failure("provider_unavailable", "Ollama is not running at the configured local endpoint.")
        except httpx.HTTPError:
            mark_local_failure("provider_error", "The local Ollama diagnostic could not be completed.")
        except ProviderError as exc:
            mark_local_failure(exc.code, str(exc))
        except Exception as exc:
            mark_local_failure("provider_error", f"Local model diagnostics failed ({type(exc).__name__}).")
        return summary
    try:
        from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError, AsyncOpenAI, AuthenticationError, RateLimitError
    except ImportError:
        summary.update(error_code="sdk_missing", message="The OpenAI Python SDK is not installed in the backend environment.")
        return summary
    summary["sdk_installed"] = True
    options: dict[str, Any] = {"api_key": settings.api_key, "timeout": settings.timeout_seconds, "max_retries": 0}
    if settings.base_url:
        options["base_url"] = settings.base_url
    generation_attempted = False

    def mark_failure(code: str, message: str) -> None:
        if generation_attempted and summary["connectivity"] == "available":
            summary.update(test_generation="failed", error_code=code, message=message)
        else:
            summary.update(connectivity="failed", error_code=code, message=message)

    try:
        async with AsyncOpenAI(**options) as client:
            summary["connectivity_checked"] = True
            models = await client.models.list()
            model_ids = {str(getattr(item, "id", "")) for item in (getattr(models, "data", None) or [])}
            summary["connectivity"] = "available"
            summary["model_available"] = settings.model in model_ids if model_ids else None
            if summary["model_available"] is False:
                summary.update(error_code="model_not_found", message="The provider is reachable, but the configured model was not listed for this account.")
                return summary
        if test_generation:
            generation_attempted = True
            fragments: list[str] = []
            async for event in create_chat_provider(settings).stream_response(
                instructions="For this provider diagnostic only, reply with the single word OK.",
                input_items=[{"role": "user", "content": "Reply with OK."}],
                tools=[],
            ):
                if event.get("type") == "delta":
                    fragments.append(str(event.get("text", "")))
            if not "".join(fragments).strip():
                raise ProviderInvalidResponse("The provider accepted the request but returned no text.")
            summary["test_generation"] = "succeeded"
            summary["message"] = "Provider connectivity and a small test generation both succeeded."
        else:
            summary["message"] = "Provider connectivity succeeded. Run the optional generation check to verify model inference."
        return summary
    except AuthenticationError:
        mark_failure("authentication_failed", "The provider rejected its credentials.")
    except RateLimitError as exc:
        if _is_quota_error(exc):
            mark_failure("quota_exceeded", "The provider account has no available quota or billing capacity.")
        else:
            mark_failure("rate_limited", "The provider is rate limiting diagnostic requests. Retry shortly.")
    except APITimeoutError:
        mark_failure("timeout", "The provider diagnostic timed out.")
    except APIConnectionError:
        mark_failure("provider_unavailable", "The configured provider endpoint could not be reached.")
    except APIStatusError as exc:
        if exc.status_code == 404:
            mark_failure("model_not_found", "The provider endpoint or configured model was not found.")
        else:
            mark_failure("provider_error", "The provider returned an error during diagnostics.")
    except ProviderError as exc:
        mark_failure(exc.code, str(exc))
    except APIError:
        mark_failure("provider_error", "The provider returned an unexpected error during diagnostics.")
    except Exception as exc:
        mark_failure("provider_error", f"Provider diagnostics failed ({type(exc).__name__}).")
    return summary
