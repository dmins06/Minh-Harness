"""VNPT AI gateway model client with process-shared Round-1 limiter and bounded retries.

Rate limits follow VNPT AI Hackathon 2026 LLM API Integration v1.2 (Section 3.8):
- Shared across the entire API key (all 3 models and all concurrent tasks):
  20 requests/minute and 200,000 tokens/minute.
- Per-model token/minute allocation (6:5:4 ratio):
  v-flash: 80,000 TPM, v-swift: 66,700 TPM, v-pro: 53,300 TPM.

Limitation: This in-memory limiter coordinates all agents running in the same
Python process (e.g., Harbor's async event loop). It cannot coordinate quota
across separate OS processes; when running from multiple processes, run a single
process with `-n 1`.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import httpx


# Round-1 default quotas from VNPT-AI-Hackathon-2026_LLM-API-Integration_v1.2.pdf (3.8)
DEFAULT_MAX_RPM = 20
DEFAULT_MAX_TPM = 200_000
DEFAULT_MAX_CONCURRENT = 3
DEFAULT_MODEL_TPM_LIMITS: dict[str, int] = {
    "v-flash": 80_000,
    "v-swift": 66_700,
    "v-pro": 53_300,
}

# Keywords in HTTP 500 error.message indicating a client/request defect rather than
# a transient server fault (PDF Section 3.7: HTTP 500 may be caused by invalid params).
_NON_RETRYABLE_500_HINTS = (
    "invalid",
    "parameter",
    "missing",
    "unsupported",
    "malformed",
    "schema",
    "bad request",
    "not found",
    "context length",
    "maximum context",
    "tool_call",
    "role",
    "json",
)


# Exception class names intentionally match Track 2 / Harbor INFRA_ERRORS so
# public-mode `track2` auto-retry recognizes unrecovered gateway failures.
class RateLimitError(RuntimeError):
    """Gateway returned HTTP 429 after bounded retries."""


class ServiceUnavailableError(RuntimeError):
    """Gateway returned HTTP 502/503/504 after bounded retries."""


class InternalServerError(RuntimeError):
    """Gateway returned transient HTTP 500 after bounded retries."""


class APIConnectionError(RuntimeError):
    """Network or timeout failure contacting gateway after bounded retries."""


class ModelClientError(RuntimeError):
    """Non-retryable model client, auth, or request-format error."""


class ContextLengthExceededError(ModelClientError):
    """Gateway rejected request because input exceeded model context window."""


@dataclass(frozen=True)
class ToolCallData:
    id: str
    name: str
    arguments_json: str

    def parsed_arguments(self) -> dict[str, Any]:
        if not self.arguments_json.strip():
            return {}
        parsed = json.loads(self.arguments_json)
        if not isinstance(parsed, dict):
            raise ValueError(
                f"Tool arguments must be a JSON object, got {type(parsed).__name__}"
            )
        return parsed


@dataclass(frozen=True)
class ModelResponse:
    model: str
    response_id: str | None
    content: str
    reasoning_content: str | None = None
    tool_calls: list[ToolCallData] = field(default_factory=list)
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cached_tokens: int | None = None


def strip_adapter_prefix(model_name: str) -> str:
    """Strip Harbor adapter prefix like 'openai/' without modifying model slashes."""
    name = model_name.strip()
    if name.startswith("openai/"):
        return name[len("openai/") :]
    return name


def model_short_name(model_name: str) -> str:
    """Return short model key (e.g. 'v-swift') from 'vnptai-hackathon-2026/v-swift'."""
    return strip_adapter_prefix(model_name).rsplit("/", 1)[-1].lower()


def parse_allowed_models(
    env_models: str | None, fallback_model_id: str | None
) -> list[str]:
    """Build ordered allowlist of gateway model names from VNPTAI_MODELS."""
    models: list[str] = []
    if env_models:
        for item in env_models.split(","):
            cleaned = strip_adapter_prefix(item)
            if cleaned and cleaned not in models:
                models.append(cleaned)
    if fallback_model_id:
        cleaned = strip_adapter_prefix(fallback_model_id)
        if cleaned and cleaned not in models:
            models.append(cleaned)
    return models


def build_chat_completions_url(base_url: str) -> str:
    """Resolve OpenAI Chat Completions endpoint without duplicating /v1."""
    cleaned = base_url.strip().rstrip("/")
    if not cleaned:
        raise ModelClientError("Gateway base_url is empty")
    if cleaned.endswith("/chat/completions"):
        return cleaned
    return f"{cleaned}/chat/completions"


class SharedRateLimiter:
    """Process-shared sliding-window RPM/TPM + per-model TPM + concurrency limiter.

    Uses a threading lock for event-window state so it remains safe even if
    multiple asyncio event loops run within the same Python process.
    """

    def __init__(
        self,
        *,
        max_rpm: int = DEFAULT_MAX_RPM,
        max_tpm: int = DEFAULT_MAX_TPM,
        model_tpm_limits: dict[str, int] | None = None,
        max_concurrent: int = DEFAULT_MAX_CONCURRENT,
        window_sec: float = 60.0,
    ) -> None:
        self.max_rpm = max_rpm
        self.max_tpm = max_tpm
        self.model_tpm_limits = dict(
            DEFAULT_MODEL_TPM_LIMITS if model_tpm_limits is None else model_tpm_limits
        )
        self.max_concurrent = max_concurrent
        self.window_sec = window_sec
        self._state_lock = threading.Lock()
        self._in_flight = 0
        self._req_times: deque[float] = deque()
        self._tok_events: deque[tuple[float, int, str]] = deque()

    def _prune(self, now: float) -> None:
        cutoff = now - self.window_sec
        while self._req_times and self._req_times[0] <= cutoff:
            self._req_times.popleft()
        while self._tok_events and self._tok_events[0][0] <= cutoff:
            self._tok_events.popleft()

    def seconds_until_window_reset(self) -> float:
        with self._state_lock:
            now = time.monotonic()
            self._prune(now)
            if self._req_times:
                return max(1.0, (self._req_times[0] + self.window_sec) - now + 0.5)
            return 15.0

    async def acquire(
        self,
        *,
        model_name: str = "",
        estimated_tokens: int = 2000,
        deadline: float | None = None,
    ) -> None:
        short = model_short_name(model_name) if model_name else ""
        model_cap = self.model_tpm_limits.get(short)

        while True:
            wait_sec = 0.0
            with self._state_lock:
                now = time.monotonic()
                self._prune(now)

                if self._in_flight >= self.max_concurrent:
                    wait_sec = max(wait_sec, 0.25)

                if len(self._req_times) >= self.max_rpm:
                    wait_sec = max(
                        wait_sec, (self._req_times[0] + self.window_sec) - now + 0.1
                    )

                total_tokens = sum(t for _, t, _ in self._tok_events)
                if self._tok_events and total_tokens + estimated_tokens > self.max_tpm:
                    wait_sec = max(
                        wait_sec,
                        (self._tok_events[0][0] + self.window_sec) - now + 0.1,
                    )

                if model_cap is not None and short:
                    model_events = [
                        (ts, tok) for ts, tok, m in self._tok_events if m == short
                    ]
                    model_tokens = sum(tok for _, tok in model_events)
                    if model_events and model_tokens + estimated_tokens > model_cap:
                        wait_sec = max(
                            wait_sec,
                            (model_events[0][0] + self.window_sec) - now + 0.1,
                        )

                if wait_sec <= 0.0:
                    self._in_flight += 1
                    self._req_times.append(now)
                    return

            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= wait_sec + 1.0:
                    raise TimeoutError(
                        "Task deadline exceeded while waiting for shared rate limit"
                    )
            await asyncio.sleep(min(wait_sec, 2.0))

    def release(self, actual_tokens: int = 0, *, model_name: str = "") -> None:
        short = model_short_name(model_name) if model_name else ""
        with self._state_lock:
            self._in_flight = max(0, self._in_flight - 1)
            if actual_tokens > 0:
                self._tok_events.append((time.monotonic(), actual_tokens, short))


_GLOBAL_LIMITER_LOCK = threading.Lock()
_GLOBAL_SHARED_LIMITER: SharedRateLimiter | None = None


def get_shared_rate_limiter() -> SharedRateLimiter:
    """Return the single process-wide SharedRateLimiter shared by all agents."""
    global _GLOBAL_SHARED_LIMITER
    with _GLOBAL_LIMITER_LOCK:
        if _GLOBAL_SHARED_LIMITER is None:
            max_rpm = int(os.environ.get("MINH_HARNESS_MAX_RPM", DEFAULT_MAX_RPM))
            max_tpm = int(os.environ.get("MINH_HARNESS_MAX_TPM", DEFAULT_MAX_TPM))
            max_conc = int(
                os.environ.get("MINH_HARNESS_MAX_CONCURRENT", DEFAULT_MAX_CONCURRENT)
            )
            _GLOBAL_SHARED_LIMITER = SharedRateLimiter(
                max_rpm=max_rpm,
                max_tpm=max_tpm,
                max_concurrent=max_conc,
            )
        return _GLOBAL_SHARED_LIMITER


def _extract_error_info(resp: httpx.Response) -> tuple[str, str]:
    """Extract (error_code, error_message) from gateway JSON error payload."""
    try:
        body = resp.json()
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict):
            code = str(err.get("code") or err.get("type") or "")
            msg = str(err.get("message") or "")
            return code, msg
    except Exception:
        pass
    return "", resp.text[:400]


def _is_non_retryable_500(code: str, message: str) -> bool:
    combined = f"{code} {message}".lower()
    return any(hint in combined for hint in _NON_RETRYABLE_500_HINTS)


class GatewayModelClient:
    """Async OpenAI Chat Completions client strictly bound to Harbor model_connection.

    Uses httpx directly (no SDK retry stacking) with single-layer bounded retries.
    """

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        allowed_models: list[str],
        default_model: str | None = None,
        limiter: SharedRateLimiter | None = None,
        request_timeout_sec: float = 90.0,
        max_retries: int = 2,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        if not base_url:
            raise ModelClientError("Missing resolved_base_url from model_connection")
        if not api_key:
            raise ModelClientError("Missing api_key from model_connection")
        if not allowed_models:
            raise ModelClientError(
                "No allowed models found in VNPTAI_MODELS or model_connection"
            )

        self.request_audit = None
        self.endpoint = build_chat_completions_url(base_url)
        self._api_key = api_key
        self.allowed_models = list(allowed_models)
        self.default_model = (
            strip_adapter_prefix(default_model)
            if default_model
            else self.allowed_models[0]
        )
        if self.default_model not in self.allowed_models:
            self.default_model = self.allowed_models[0]

        self.limiter = limiter or get_shared_rate_limiter()
        self.request_timeout_sec = request_timeout_sec
        self.max_retries = max_retries
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(request_timeout_sec)
        )

    @classmethod
    def from_harbor_connection(
        cls,
        model_connection: Any,
        *,
        limiter: SharedRateLimiter | None = None,
        request_timeout_sec: float = 90.0,
        max_retries: int = 2,
        http_client: httpx.AsyncClient | None = None,
    ) -> "GatewayModelClient":
        base_url = getattr(model_connection, "resolved_base_url", None) or getattr(
            model_connection, "execution_base_url", None
        )
        api_key = getattr(model_connection, "api_key", None)
        model_id = getattr(model_connection, "model_id", None)
        allowed = parse_allowed_models(os.environ.get("VNPTAI_MODELS"), model_id)
        return cls(
            base_url=base_url or "",
            api_key=api_key or "",
            allowed_models=allowed,
            default_model=model_id,
            limiter=limiter or get_shared_rate_limiter(),
            request_timeout_sec=request_timeout_sec,
            max_retries=max_retries,
            http_client=http_client,
        )

    def select_model(self, preferred_suffix: str | None = None) -> str:
        """Select a model by suffix/name from allowed_models without assuming index."""
        if preferred_suffix:
            for candidate in self.allowed_models:
                if candidate == preferred_suffix or candidate.endswith(
                    f"/{preferred_suffix}"
                ):
                    return candidate
        return self.default_model

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    @staticmethod
    def _estimate_prompt_tokens(messages: list[dict[str, Any]]) -> int:
        chars = 0
        image_tokens = 0
        for msg in messages:
            content = msg.get("content")
            if isinstance(content, str):
                chars += len(content)
            elif isinstance(content, list):
                for part in content:
                    if not isinstance(part, dict):
                        continue
                    if part.get("type") == "text":
                        chars += len(str(part.get("text") or ""))
                    elif part.get("type") == "image_url":
                        image_tokens += 1800
        return max(500, (chars // 3) + image_tokens)

    async def chat_completion(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = 4096,
        reasoning_effort: str | None = None,
        deadline: float | None = None,
    ) -> ModelResponse:
        chosen_model = strip_adapter_prefix(model) if model else self.default_model
        if chosen_model not in self.allowed_models:
            raise ModelClientError(
                f"Model {chosen_model!r} is not in allowed VNPTAI_MODELS: {self.allowed_models}"
            )

        payload: dict[str, Any] = {
            "model": chosen_model,
            "messages": messages,
            "stream": False,
            "temperature": temperature,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice or "auto"
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if (
            reasoning_effort
            and reasoning_effort in ("low", "medium", "xhigh")
            and chosen_model.endswith("/v-pro")
        ):
            payload["reasoning_effort"] = reasoning_effort

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        estimated = self._estimate_prompt_tokens(messages)
        last_exc: Exception | None = None

        for attempt in range(self.max_retries + 1):
            remaining = None
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 3.0:
                    raise TimeoutError("Task deadline reached before model call")

            timeout_sec = (
                min(self.request_timeout_sec, max(remaining - 1.5, 3.0))
                if remaining is not None
                else self.request_timeout_sec
            )

            await self.limiter.acquire(
                model_name=chosen_model,
                estimated_tokens=estimated,
                deadline=deadline,
            )
            recorded_tokens = 0
            try:
                if self.request_audit is not None:
                    self.request_audit.request(payload, attempt)
                resp = await self._client.post(
                    self.endpoint,
                    headers=headers,
                    json=payload,
                    timeout=timeout_sec,
                )
            except (
                httpx.TimeoutException,
                httpx.NetworkError,
                httpx.RemoteProtocolError,
            ) as exc:
                self.limiter.release(0, model_name=chosen_model)
                last_exc = APIConnectionError(f"Gateway connection error: {exc}")
                if attempt < self.max_retries:
                    await self._backoff(attempt, deadline)
                    continue
                raise last_exc from exc
            except BaseException:
                self.limiter.release(0, model_name=chosen_model)
                raise

            try:
                if resp.status_code == 200:
                    data = resp.json()
                    parsed = self._parse_response(data, fallback_model=chosen_model)
                    recorded_tokens = (parsed.prompt_tokens or 0) + (
                        parsed.completion_tokens or 0
                    )
                    return parsed

                err_code, err_msg = _extract_error_info(resp)
                err_summary = (
                    f"Gateway HTTP {resp.status_code}"
                    + (f" [{err_code}]" if err_code else "")
                    + f": {err_msg[:300]}"
                )

                if resp.status_code == 400:
                    if (
                        err_code.lower() == "bad_request"
                        or "context" in err_msg.lower()
                        or "token" in err_msg.lower()
                    ):
                        raise ContextLengthExceededError(err_summary)
                    raise ModelClientError(err_summary)

                if resp.status_code in (401, 403, 404, 422):
                    raise ModelClientError(err_summary)

                if resp.status_code == 429:
                    last_exc = RateLimitError(err_summary)
                    if attempt < self.max_retries:
                        retry_after = self._parse_retry_after(
                            resp.headers.get("retry-after")
                        )
                        # Wait into next minute window per BTC PDF Section 3.8
                        wait_min = (
                            retry_after
                            if retry_after is not None
                            else self.limiter.seconds_until_window_reset()
                        )
                        await self._backoff(attempt, deadline, min_delay=wait_min)
                        continue
                    raise last_exc

                if resp.status_code == 500:
                    # Distinguish request/parameter 500 from transient server 500 (PDF 3.7)
                    if _is_non_retryable_500(err_code, err_msg):
                        raise ModelClientError(
                            f"Non-retryable request defect (HTTP 500): {err_summary}"
                        )
                    last_exc = InternalServerError(err_summary)
                    if attempt < self.max_retries:
                        await self._backoff(attempt, deadline)
                        continue
                    raise last_exc

                if resp.status_code in (502, 503, 504):
                    last_exc = ServiceUnavailableError(err_summary)
                    if attempt < self.max_retries:
                        await self._backoff(attempt, deadline)
                        continue
                    raise last_exc

                raise ModelClientError(err_summary)
            finally:
                self.limiter.release(recorded_tokens, model_name=chosen_model)

        raise last_exc or APIConnectionError("Model call failed after retries")

    @staticmethod
    def _parse_retry_after(value: str | None) -> float | None:
        if not value:
            return None
        try:
            parsed = float(value)
            return max(0.0, min(parsed, 65.0))
        except ValueError:
            return None

    @staticmethod
    async def _backoff(
        attempt: int, deadline: float | None, *, min_delay: float | None = None
    ) -> None:
        delay = min(20.0, (2.0 * (2**attempt)) + random.uniform(0.2, 1.0))
        if min_delay is not None:
            delay = min(65.0, max(delay, min_delay))
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= delay + 3.0:
                raise TimeoutError("Task deadline exceeded during gateway retry backoff")
        await asyncio.sleep(delay)

    @staticmethod
    def _parse_response(data: dict[str, Any], *, fallback_model: str) -> ModelResponse:
        choices = data.get("choices") or []
        if not choices:
            raise ModelClientError("Gateway response missing choices")
        choice = choices[0] or {}
        message = choice.get("message") or {}
        content = message.get("content") or ""
        if isinstance(content, list):
            content = "\n".join(
                part.get("text", "")
                for part in content
                if isinstance(part, dict) and part.get("type") == "text"
            )

        raw_tool_calls = message.get("tool_calls") or []
        tool_calls: list[ToolCallData] = []
        for idx, tc in enumerate(raw_tool_calls):
            fn = tc.get("function") or {}
            args = fn.get("arguments", "{}")
            if not isinstance(args, str):
                args = json.dumps(args, ensure_ascii=False)
            tool_calls.append(
                ToolCallData(
                    id=str(tc.get("id") or f"call_{idx + 1}"),
                    name=str(fn.get("name") or ""),
                    arguments_json=args,
                )
            )

        usage = data.get("usage") or {}
        prompt_details = usage.get("prompt_tokens_details") or {}
        cached_tokens = prompt_details.get("cached_tokens")
        if cached_tokens is None:
            cached_tokens = usage.get("cached_tokens")

        response_id = data.get("id")
        if response_id is not None:
            response_id = str(response_id)

        return ModelResponse(
            model=str(data.get("model") or fallback_model),
            response_id=response_id,
            content=str(content),
            reasoning_content=message.get("reasoning_content"),
            tool_calls=tool_calls,
            finish_reason=choice.get("finish_reason"),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            cached_tokens=cached_tokens,
        )
