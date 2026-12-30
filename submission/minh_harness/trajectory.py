"""ATIF-v1.8 trajectory recorder with atomic writes and secret redaction."""

from __future__ import annotations

import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from harbor.models.trajectories.agent import Agent as TrajectoryAgent
from harbor.models.trajectories.final_metrics import FinalMetrics
from harbor.models.trajectories.metrics import Metrics
from harbor.models.trajectories.observation import Observation
from harbor.models.trajectories.observation_result import ObservationResult
from harbor.models.trajectories.step import Step
from harbor.models.trajectories.tool_call import ToolCall
from harbor.models.trajectories.trajectory import Trajectory
from harbor.utils.trajectory_utils import format_trajectory_json


_BEARER_RE = re.compile(r"(?i)(Bearer\s+)([A-Za-z0-9._~+/=-]{8,})")
_COOKIE_RE = re.compile(r"(?i)(Cookie:\s*)([^\r\n]+)")
_SESSION_RE = re.compile(r"(?i)(\bsession=)([A-Za-z0-9._~+/=-]{6,})")
_GUI_TOK_RE = re.compile(r"\b(gui-[A-Za-z0-9._-]{6,})\b")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SecretRedactor:
    """Redacts known secrets and auth headers before writing logs/trajectories."""

    def __init__(self, secrets: list[str] | None = None) -> None:
        self._secrets = sorted(
            {s for s in (secrets or []) if s and len(s) >= 6},
            key=len,
            reverse=True,
        )

    def redact_text(self, text: str) -> str:
        result = text
        for secret in self._secrets:
            if secret in result:
                result = result.replace(secret, "[REDACTED]")
        result = _BEARER_RE.sub(r"\1[REDACTED]", result)
        result = _COOKIE_RE.sub(r"\1[REDACTED]", result)
        result = _SESSION_RE.sub(r"\1[REDACTED]", result)
        result = _GUI_TOK_RE.sub("[REDACTED_GUI_TOKEN]", result)
        return result

    def redact_obj(self, obj: Any) -> Any:
        if isinstance(obj, str):
            return self.redact_text(obj)
        if isinstance(obj, list):
            return [self.redact_obj(item) for item in obj]
        if isinstance(obj, dict):
            return {str(k): self.redact_obj(v) for k, v in obj.items()}
        return obj


class TrajectoryRecorder:
    """Builds and atomically persists Harbor ATIF-v1.8 trajectory.json."""

    def __init__(
        self,
        logs_dir: Path,
        *,
        agent_name: str,
        agent_version: str,
        default_model_name: str | None = None,
        session_id: str | None = None,
        tool_definitions: list[dict[str, Any]] | None = None,
        secrets: list[str] | None = None,
    ) -> None:
        self.logs_dir = Path(logs_dir)
        self.trajectory_path = self.logs_dir / "trajectory.json"
        self.session_id = session_id
        self.redactor = SecretRedactor(secrets)
        self._agent = TrajectoryAgent(
            name=agent_name,
            version=agent_version,
            model_name=default_model_name,
            tool_definitions=tool_definitions,
        )
        self._steps: list[Step] = []
        self._total_prompt_tokens = 0
        self._total_completion_tokens = 0
        self._total_cached_tokens = 0

    @property
    def steps(self) -> list[Step]:
        return list(self._steps)

    def add_user_step(self, message: str, *, extra: dict[str, Any] | None = None) -> Step:
        step = Step(
            step_id=len(self._steps) + 1,
            timestamp=_utc_now_iso(),
            source="user",
            message=self.redactor.redact_text(message),
            extra=self.redactor.redact_obj(extra) if extra else None,
        )
        self._steps.append(step)
        self.flush()
        return step

    def add_system_step(self, message: str, *, extra: dict[str, Any] | None = None) -> Step:
        step = Step(
            step_id=len(self._steps) + 1,
            timestamp=_utc_now_iso(),
            source="system",
            message=self.redactor.redact_text(message),
            extra=self.redactor.redact_obj(extra) if extra else None,
        )
        self._steps.append(step)
        self.flush()
        return step

    def add_agent_step(
        self,
        *,
        model_name: str,
        message: str,
        response_id: str | None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        cached_tokens: int | None = None,
        reasoning_content: str | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        observations: list[dict[str, Any]] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> Step:
        if prompt_tokens:
            self._total_prompt_tokens += prompt_tokens
        if completion_tokens:
            self._total_completion_tokens += completion_tokens
        if cached_tokens:
            self._total_cached_tokens += cached_tokens

        parsed_tool_calls: list[ToolCall] | None = None
        if tool_calls:
            parsed_tool_calls = [
                ToolCall(
                    tool_call_id=str(tc["tool_call_id"]),
                    function_name=str(tc["function_name"]),
                    arguments=self.redactor.redact_obj(tc.get("arguments") or {}),
                )
                for tc in tool_calls
            ]

        parsed_observation: Observation | None = None
        if observations:
            parsed_observation = Observation(
                results=[
                    ObservationResult(
                        source_call_id=obs.get("source_call_id"),
                        content=self.redactor.redact_text(str(obs.get("content", ""))),
                    )
                    for obs in observations
                ]
            )

        metrics_extra: dict[str, Any] | None = (
            {"response_id": response_id} if response_id else None
        )
        metrics = Metrics(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cached_tokens=cached_tokens,
            extra=metrics_extra,
        )

        step_extra: dict[str, Any] = dict(extra or {})
        if response_id:
            step_extra["response_id"] = response_id

        step = Step(
            step_id=len(self._steps) + 1,
            timestamp=_utc_now_iso(),
            source="agent",
            model_name=model_name,
            message=self.redactor.redact_text(message),
            reasoning_content=(
                self.redactor.redact_text(reasoning_content)
                if reasoning_content
                else None
            ),
            tool_calls=parsed_tool_calls,
            observation=parsed_observation,
            metrics=metrics,
            llm_call_count=1,
            extra=self.redactor.redact_obj(step_extra) if step_extra else None,
        )
        self._steps.append(step)
        self.flush()
        return step

    def build(self) -> Trajectory:
        final_metrics = FinalMetrics(
            total_prompt_tokens=self._total_prompt_tokens,
            total_completion_tokens=self._total_completion_tokens,
            total_cached_tokens=self._total_cached_tokens,
            total_steps=len(self._steps),
        )
        return Trajectory(
            schema_version="ATIF-v1.8",
            session_id=self.session_id,
            agent=self._agent,
            steps=self._steps,
            final_metrics=final_metrics,
        )

    def flush(self) -> Path:
        """Atomically serialize and write trajectory.json into self.logs_dir."""
        if not self._steps:
            return self.trajectory_path
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        trajectory = self.build()
        payload = format_trajectory_json(trajectory.to_json_dict(exclude_none=True))
        fd, tmp_name = tempfile.mkstemp(
            prefix=".trajectory_", suffix=".tmp", dir=str(self.logs_dir)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, self.trajectory_path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        return self.trajectory_path
