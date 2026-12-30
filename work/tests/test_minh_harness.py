"""Unit and simulated end-to-end tests for minh_harness (Harbor 0.27.0)."""

from __future__ import annotations

import importlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import httpx
import openpyxl
import pytest
from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment, ExecResult
from harbor.models.agent.context import AgentContext
from harbor.models.trajectories.trajectory import Trajectory

from minh_harness.agent import MinhAgent
from minh_harness.models import (
    GatewayModelClient,
    ModelClientError,
    RateLimitError,
    SharedRateLimiter,
    build_chat_completions_url,
    parse_allowed_models,
)
from minh_harness.trajectory import TrajectoryRecorder


WORKSPACE = Path("/home/dmin/Agentix")
SUBMISSION_DIR = WORKSPACE / "submission"
KIT_D2_DIR = WORKSPACE / "extracted/kit/tasks/examples/d2.tra-nhieu-ma.s0004"


class LocalFakeEnvironment(BaseEnvironment):
    """Minimal BaseEnvironment double mapping `/app/...` into a temp root dir."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir
        (self.root_dir / "app" / "files").mkdir(parents=True, exist_ok=True)
        (self.root_dir / "app" / "output").mkdir(parents=True, exist_ok=True)

    @staticmethod
    def type():
        return "fake"

    @property
    def is_mounted(self) -> bool:
        return False

    @property
    def supports_healthcheck(self) -> bool:
        return False

    def _validate_definition(self) -> None:
        pass

    async def start(self, force_build: bool) -> None:
        pass

    async def stop(self, delete: bool) -> None:
        pass

    def _map(self, task_path: str) -> Path:
        rel = task_path.lstrip("/")
        return self.root_dir / rel

    async def exec(
        self,
        command: str,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout_sec: int | None = None,
        user: str | int | None = None,
    ) -> ExecResult:
        # Rewrite /app paths to local fake root so standard shell commands work
        rewritten = command.replace("/app", str(self.root_dir / "app"))
        run_cwd = str(self._map(cwd)) if cwd else str(self.root_dir / "app")
        proc = subprocess.run(
            ["bash", "-lc", rewritten],
            cwd=run_cwd,
            capture_output=True,
            text=True,
            timeout=timeout_sec or 30,
        )
        return ExecResult(
            stdout=proc.stdout, stderr=proc.stderr, return_code=proc.returncode
        )

    async def upload_file(self, source_path: Path | str, target_path: str) -> None:
        dst = self._map(target_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_path, dst)

    async def upload_dir(self, source_dir: Path | str, target_dir: str) -> None:
        dst = self._map(target_dir)
        shutil.copytree(source_dir, dst, dirs_exist_ok=True)

    async def download_file(self, source_path: str, target_path: Path | str) -> None:
        src = self._map(source_path)
        Path(target_path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target_path)

    async def download_dir(self, source_dir: str, target_dir: Path | str) -> None:
        src = self._map(source_dir)
        shutil.copytree(src, target_dir, dirs_exist_ok=True)


def test_submission_packaging_and_import_contract() -> None:
    sub_json = json.loads((SUBMISSION_DIR / "submission.json").read_text(encoding="utf-8"))
    import_path = sub_json["agent_import_path"]
    assert import_path == "minh_harness.agent:MinhAgent"

    mod_name, cls_name = import_path.split(":")
    cls = getattr(importlib.import_module(mod_name), cls_name)
    assert issubclass(cls, BaseAgent)
    assert cls.capabilities.base_url is True
    assert cls.capabilities.atif is True
    assert cls.MODEL_CONNECTION is not None

    dockerfile = (SUBMISSION_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert "--platform=linux/amd64" in dockerfile
    assert "python:3.12" in dockerfile
    assert "WORKDIR /harness" in dockerfile
    assert "VOLUME" not in dockerfile

    reqs = (SUBMISSION_DIR / "requirements.txt").read_text(encoding="utf-8")
    assert "harbor==0.27.0" in reqs

    # Hygiene: no secrets, gold, solution, or kit inside submission/
    for path in SUBMISSION_DIR.rglob("*"):
        assert not path.name.startswith(".env"), f"Unexpected env file: {path}"
        assert path.suffix not in {".pem", ".key"}, f"Unexpected key file: {path}"
        assert path.name != "gold.json", f"Unexpected gold file: {path}"
        assert "solution" not in path.parts, f"Unexpected solution dir: {path}"


def test_harbor_model_connection_resolution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VNPTAI_API_KEY", "sk-test-secret-123456")
    monkeypatch.setenv(
        "VNPTAI_MODELS",
        "vnptai-hackathon-2026/v-flash,vnptai-hackathon-2026/v-swift,vnptai-hackathon-2026/v-pro",
    )
    agent = MinhAgent(
        logs_dir=tmp_path / "logs",
        model_name="openai/vnptai-hackathon-2026/v-flash",
        base_url="https://gateway.example.invalid/v1",
        model_api_key_name="VNPTAI_API_KEY",
        model_api_format="openai_chat_completions",
    )
    conn = agent.model_connection
    assert conn.resolved_base_url == "https://gateway.example.invalid/v1"
    assert conn.api_key == "sk-test-secret-123456"
    assert conn.model_id == "vnptai-hackathon-2026/v-flash"


def test_model_url_and_allowlist_helpers() -> None:
    assert (
        build_chat_completions_url("https://gw.example.com/v1")
        == "https://gw.example.com/v1/chat/completions"
    )
    assert (
        build_chat_completions_url("https://gw.example.com/v1/")
        == "https://gw.example.com/v1/chat/completions"
    )
    assert (
        build_chat_completions_url("https://gw.example.com/v1/chat/completions")
        == "https://gw.example.com/v1/chat/completions"
    )
    allowed = parse_allowed_models(
        "vnptai-hackathon-2026/v-flash, openai/vnptai-hackathon-2026/v-pro",
        "openai/vnptai-hackathon-2026/v-flash",
    )
    assert allowed == [
        "vnptai-hackathon-2026/v-flash",
        "vnptai-hackathon-2026/v-pro",
    ]


@pytest.mark.asyncio
async def test_model_client_retry_and_disallowed_model() -> None:
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(429, text="rate limited", headers={"retry-after": "0"})
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-real-001",
                "model": "vnptai-hackathon-2026/v-flash",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "done"},
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4},
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = GatewayModelClient(
            base_url="https://gw.example.invalid/v1",
            api_key="sk-secret-value-999",
            allowed_models=["vnptai-hackathon-2026/v-flash"],
            limiter=SharedRateLimiter(),
            max_retries=2,
            http_client=http_client,
        )
        with pytest.raises(ModelClientError):
            await client.chat_completion(
                messages=[{"role": "user", "content": "hi"}],
                model="unauthorized/model",
            )
        resp = await client.chat_completion(
            messages=[{"role": "user", "content": "hi"}]
        )
        assert attempts["count"] == 2
        assert resp.response_id == "chatcmpl-real-001"
        assert resp.prompt_tokens == 12
        assert resp.completion_tokens == 4


@pytest.mark.asyncio
async def test_model_client_raises_rate_limit_after_retries() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="too many requests", headers={"retry-after": "0"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = GatewayModelClient(
            base_url="https://gw.example.invalid/v1",
            api_key="sk-secret-value-999",
            allowed_models=["vnptai-hackathon-2026/v-flash"],
            max_retries=1,
            http_client=http_client,
        )
        with pytest.raises(RateLimitError):
            await client.chat_completion(messages=[{"role": "user", "content": "hi"}])


def test_trajectory_atif_validation_and_secret_redaction(tmp_path: Path) -> None:
    secret = "sk-super-secret-team-key-xyz"
    rec = TrajectoryRecorder(
        tmp_path,
        agent_name="minh-harness",
        agent_version="0.1.0",
        default_model_name="vnptai-hackathon-2026/v-flash",
        session_id="sess-1",
        secrets=[secret],
    )
    rec.add_user_step(f"Do task with key {secret}")
    rec.add_agent_step(
        model_name="vnptai-hackathon-2026/v-flash",
        message="Calling inspect_xlsx with Authorization: Bearer tok_abcdefghij1234",
        response_id="resp-abc-123",
        prompt_tokens=100,
        completion_tokens=20,
        tool_calls=[
            {
                "tool_call_id": "call_1",
                "function_name": "inspect_xlsx",
                "arguments": {"path": "/app/files/data.xlsx"},
            }
        ],
        observations=[
            {
                "source_call_id": "call_1",
                "content": f"Cookie: session=abc123; leaked={secret}",
            }
        ],
    )

    raw_text = (tmp_path / "trajectory.json").read_text(encoding="utf-8")
    assert secret not in raw_text
    assert "tok_abcdefghij1234" not in raw_text
    assert "session=abc123" not in raw_text
    assert "resp-abc-123" in raw_text

    parsed = Trajectory.model_validate(json.loads(raw_text))
    assert parsed.schema_version == "ATIF-v1.8"
    assert len(parsed.steps) == 2
    assert parsed.steps[1].extra["response_id"] == "resp-abc-123"
    assert parsed.final_metrics.total_prompt_tokens == 100


@pytest.mark.asyncio
async def test_end_to_end_agent_loop_on_d2_xlsx(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Runs MinhAgent end-to-end against a fake environment containing real d2 data.xlsx."""
    fake_root = tmp_path / "task_fs"
    env = LocalFakeEnvironment(fake_root)
    src_xlsx = KIT_D2_DIR / "environment/files/data.xlsx"
    shutil.copy2(src_xlsx, fake_root / "app/files/data.xlsx")
    original_bytes = (fake_root / "app/files/data.xlsx").read_bytes()
    instruction = (KIT_D2_DIR / "instruction.md").read_text(encoding="utf-8")

    fake_key = "sk-e2e-secret-token-987654"
    monkeypatch.setenv("VNPTAI_API_KEY", fake_key)
    monkeypatch.setenv("VNPTAI_MODELS", "vnptai-hackathon-2026/v-flash")

    # Mock gateway drives the agent dynamically using tool results (no hardcoded answers)
    turn = {"n": 0}

    def gateway_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {fake_key}"
        body = json.loads(request.content.decode("utf-8"))
        assert body["stream"] is False
        assert body["model"] == "vnptai-hackathon-2026/v-flash"

        turn["n"] += 1
        if turn["n"] == 1:
            return httpx.Response(
                200,
                json={
                    "id": "resp-turn-1",
                    "model": body["model"],
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "tool_calls",
                            "message": {
                                "role": "assistant",
                                "content": "Inspecting /app/files/data.xlsx.",
                                "tool_calls": [
                                    {
                                        "id": "tc_1",
                                        "type": "function",
                                        "function": {
                                            "name": "inspect_xlsx",
                                            "arguments": json.dumps(
                                                {"path": "/app/files/data.xlsx"}
                                            ),
                                        },
                                    }
                                ],
                            },
                        }
                    ],
                    "usage": {"prompt_tokens": 200, "completion_tokens": 30},
                },
            )

        if turn["n"] == 2:
            # Parse tool output from previous turn dynamically
            tool_msg = next(
                m for m in reversed(body["messages"]) if m.get("role") == "tool"
            )
            inspected = json.loads(tool_msg["content"])
            cells = inspected["sheets"]["Sheet1"]["non_empty_cells"]
            lookup: dict[str, str] = {}
            for coord, val in cells.items():
                if coord.startswith("G"):
                    row_num = coord[1:]
                    if int(row_num) >= 5 and f"H{row_num}" in cells:
                        lookup[str(val).strip()] = str(cells[f"H{row_num}"]).strip()

            updates: dict[str, Any] = {}
            for row_idx in range(5, 12):
                raw_codes = str(cells.get(f"C{row_idx}", "") or "")
                groups = set()
                for code in raw_codes.split(";"):
                    code = code.strip()
                    if code and code in lookup:
                        groups.add(lookup[code])
                ordered = sorted(
                    groups,
                    key=lambda g: int(re.search(r"\d+", g).group())
                    if re.search(r"\d+", g)
                    else 0,
                )
                updates[f"D{row_idx}"] = ", ".join(ordered) if ordered else None

            return httpx.Response(
                200,
                json={
                    "id": "resp-turn-2",
                    "model": body["model"],
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "tool_calls",
                            "message": {
                                "role": "assistant",
                                "content": "Writing computed groups to /app/output/data.xlsx.",
                                "tool_calls": [
                                    {
                                        "id": "tc_2",
                                        "type": "function",
                                        "function": {
                                            "name": "update_xlsx_cells",
                                            "arguments": json.dumps(
                                                {
                                                    "source_path": "/app/files/data.xlsx",
                                                    "target_path": "/app/output/data.xlsx",
                                                    "updates": {"Sheet1": updates},
                                                }
                                            ),
                                        },
                                    }
                                ],
                            },
                        }
                    ],
                    "usage": {"prompt_tokens": 350, "completion_tokens": 60},
                },
            )

        return httpx.Response(
            200,
            json={
                "id": "resp-turn-3",
                "model": body["model"],
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": "Output written, finishing task.",
                            "tool_calls": [
                                {
                                    "id": "tc_3",
                                    "type": "function",
                                    "function": {
                                        "name": "finish_task",
                                        "arguments": json.dumps(
                                            {
                                                "summary": "Populated D5:D11 in /app/output/data.xlsx",
                                                "output_paths": ["/app/output/data.xlsx"],
                                            }
                                        ),
                                    },
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 400, "completion_tokens": 25},
            },
        )

    # Patch httpx.AsyncClient inside models.py to use our MockTransport
    real_async_client = httpx.AsyncClient

    def patched_async_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(gateway_handler)
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr("minh_harness.models.httpx.AsyncClient", patched_async_client)

    logs_dir = tmp_path / "logs"
    agent = MinhAgent(
        logs_dir=logs_dir,
        model_name="openai/vnptai-hackathon-2026/v-flash",
        base_url="https://gateway.example.invalid/v1",
        model_api_key_name="VNPTAI_API_KEY",
        model_api_format="openai_chat_completions",
    )
    context = AgentContext()

    await agent.setup(env)
    await agent.run(instruction, env, context)

    # 1. Source file untouched
    assert (fake_root / "app/files/data.xlsx").read_bytes() == original_bytes

    # 2. Output file valid and sheets preserved
    out_xlsx = fake_root / "app/output/data.xlsx"
    assert out_xlsx.is_file()
    wb = openpyxl.load_workbook(out_xlsx, data_only=False)
    try:
        assert wb.sheetnames == ["Sheet1"]
        ws = wb["Sheet1"]
        non_empty_d = [ws[f"D{r}"].value for r in range(5, 12) if ws[f"D{r}"].value]
        assert len(non_empty_d) > 0
    finally:
        wb.close()

    # 3. Trajectory valid ATIF-v1.8, response_ids recorded, key redacted
    traj_raw = (logs_dir / "trajectory.json").read_text(encoding="utf-8")
    assert fake_key not in traj_raw
    traj = Trajectory.model_validate(json.loads(traj_raw))
    assert len(traj.steps) == 4  # 1 user + 3 agent turns
    assert traj.steps[1].extra["response_id"] == "resp-turn-1"
    assert traj.steps[2].extra["response_id"] == "resp-turn-2"
    assert traj.steps[3].extra["response_id"] == "resp-turn-3"

    # 4. Context tokens populated
    assert context.n_input_tokens == 950
    assert context.n_output_tokens == 115


def test_round1_shared_limiter_singleton_and_defaults(tmp_path: Path) -> None:
    from minh_harness.models import (
        DEFAULT_MAX_RPM,
        DEFAULT_MAX_TPM,
        DEFAULT_MODEL_TPM_LIMITS,
        get_shared_rate_limiter,
    )

    lim1 = get_shared_rate_limiter()
    lim2 = get_shared_rate_limiter()
    assert lim1 is lim2
    assert lim1.max_rpm == DEFAULT_MAX_RPM == 20
    assert lim1.max_tpm == DEFAULT_MAX_TPM == 200_000
    assert lim1.model_tpm_limits == DEFAULT_MODEL_TPM_LIMITS
    assert lim1.model_tpm_limits["v-flash"] == 80_000
    assert lim1.model_tpm_limits["v-swift"] == 66_700
    assert lim1.model_tpm_limits["v-pro"] == 53_300

    a1 = MinhAgent(logs_dir=tmp_path / "l1")
    a2 = MinhAgent(logs_dir=tmp_path / "l2")
    assert a1._shared_limiter is a2._shared_limiter


@pytest.mark.asyncio
async def test_http_500_request_defect_not_retried_vs_transient_500() -> None:
    from minh_harness.models import ContextLengthExceededError, InternalServerError

    calls = {"n": 0}

    def bad_param_500(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(
            500,
            json={"error": {"code": "http_500", "message": "Invalid parameter: top_k"}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(bad_param_500)) as hc:
        client = GatewayModelClient(
            base_url="https://gw.example.invalid/v1",
            api_key="sk-secret-123456",
            allowed_models=["vnptai-hackathon-2026/v-swift"],
            limiter=SharedRateLimiter(),
            max_retries=2,
            http_client=hc,
        )
        with pytest.raises(ModelClientError):
            await client.chat_completion(messages=[{"role": "user", "content": "hi"}])
        assert calls["n"] == 1  # Must NOT retry parameter defect 500

    calls["n"] = 0

    def transient_500(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(
            500,
            json={"error": {"code": "internal_error", "message": "upstream overloaded"}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(transient_500)) as hc:
        client = GatewayModelClient(
            base_url="https://gw.example.invalid/v1",
            api_key="sk-secret-123456",
            allowed_models=["vnptai-hackathon-2026/v-swift"],
            limiter=SharedRateLimiter(),
            max_retries=1,
            http_client=hc,
        )
        with pytest.raises(InternalServerError):
            await client.chat_completion(messages=[{"role": "user", "content": "hi"}])
        assert calls["n"] == 2

    def ctx_400(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"code": "bad_request", "message": "context length exceeded"}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(ctx_400)) as hc:
        client = GatewayModelClient(
            base_url="https://gw.example.invalid/v1",
            api_key="sk-secret-123456",
            allowed_models=["vnptai-hackathon-2026/v-swift"],
            limiter=SharedRateLimiter(),
            max_retries=1,
            http_client=hc,
        )
        with pytest.raises(ContextLengthExceededError):
            await client.chat_completion(messages=[{"role": "user", "content": "hi"}])


@pytest.mark.asyncio
async def test_pdf_and_image_tools_offline(tmp_path: Path) -> None:
    from minh_harness.tools.env_tools import TaskEnvironmentTools, format_tool_result

    env = LocalFakeEnvironment(tmp_path / "task_fs")
    tools = TaskEnvironmentTools(env)

    # Copy real d1 PDF and d4 PNG into fake task environment
    d1_pdf = WORKSPACE / "work/kit/tasks/examples/d1.tra-cuu-doanh-so.s0001/environment/files/quy_uoc_bao_cao_doanh_so.pdf"
    d4_png = WORKSPACE / "work/kit/tasks/examples/d4.tong-tien-hoa-don.s0008/environment/files/hoa_don/HD_5953.png"
    shutil.copy2(d1_pdf, env.root_dir / "app/files/policy.pdf")
    shutil.copy2(d4_png, env.root_dir / "app/files/invoice.png")

    pdf_res = await tools.execute("read_pdf", {"path": "/app/files/policy.pdf"})
    assert pdf_res["ok"] is True
    assert pdf_res["total_pages"] >= 1
    assert any(len(txt) > 50 for txt in pdf_res["text_by_page"].values())

    img_res = await tools.execute("inspect_image", {"path": "/app/files/invoice.png"})
    assert img_res["ok"] is True
    atts = img_res.get("_image_attachments") or []
    assert len(atts) == 1
    assert atts[0]["data_url"].startswith("data:image/png;base64,")
    # Ensure base64 image payload is stripped from tool JSON text
    serialized = format_tool_result(img_res)
    assert "data:image/png;base64," not in serialized


@pytest.mark.asyncio
async def test_web_request_cookie_privacy_and_idempotency(tmp_path: Path) -> None:
    import http.server
    import threading
    from minh_harness.tools.env_tools import TaskEnvironmentTools

    received_cookies: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            received_cookies.append(self.headers.get("Cookie", ""))
            body = json.dumps({"status": "authenticated"}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Set-Cookie", "session=should_not_leak")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = LocalFakeEnvironment(tmp_path / "task_fs")
        secret_cookie = "session=very_secret_cookie_value_999"
        (env.root_dir / "app/.session").write_text(secret_cookie, encoding="utf-8")
        tools = TaskEnvironmentTools(env)

        res = await tools.execute(
            "web_request",
            {
                "url": f"http://127.0.0.1:{port}/admin",
                "method": "GET",
                "cookie_file": str(env.root_dir / "app/.session"),
            },
        )
        assert res["ok"] is True
        assert res["status_code"] == 200
        assert received_cookies == [secret_cookie]
        dumped = json.dumps(res)
        assert secret_cookie not in dumped
        assert "should_not_leak" not in dumped

        # Mutating request failure must emit idempotency_warning
        fail_res = await tools.execute(
            "web_request",
            {"url": "http://127.0.0.1:1/orders", "method": "POST", "json_body": {"id": 1}},
        )
        assert fail_res["ok"] is False
        assert "idempotency_warning" in fail_res
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.asyncio
async def test_verifier_detects_duplicate_csv_keys_and_modified_inputs(tmp_path: Path) -> None:
    from minh_harness.verify import OutputVerifier

    env = LocalFakeEnvironment(tmp_path / "task_fs")
    (env.root_dir / "app/files/orig.txt").write_text("original", encoding="utf-8")
    verifier = OutputVerifier(env)
    snap = await verifier.snapshot_protected_inputs()

    # Write CSV with duplicate key AND modify original input
    (env.root_dir / "app/output/ket_qua.csv").write_text(
        "truong,gia_tri\ntong_tien,1000\ntong_tien,2000\n", encoding="utf-8"
    )
    (env.root_dir / "app/files/orig.txt").write_text("tampered", encoding="utf-8")

    report = await verifier.verify(
        "Ghi vào /app/output/ket_qua.csv",
        initial_input_hashes=snap,
    )
    assert report.ok is False
    assert any("duplicate keys" in issue for issue in report.issues)
    assert any("Protected input files changed" in issue for issue in report.issues)


def test_proactive_tool_output_compaction_keeps_recent_and_shrinks_old() -> None:
    from minh_harness.agent import _compact_old_tool_outputs

    big = "X" * 5000
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "inst"},
    ]
    for i in range(6):
        messages.append({"role": "tool", "tool_call_id": f"c{i}", "content": big})

    changed = _compact_old_tool_outputs(messages, keep_recent_tools=4, max_old_chars=1000)
    assert changed is True
    # First 2 tool messages compacted; last 4 kept full
    assert len(messages[2]["content"]) < 1100
    assert "compacted" in messages[2]["content"]
    assert len(messages[3]["content"]) < 1100
    for idx in range(4, 8):
        assert len(messages[idx]["content"]) == 5000


def test_html_noise_stripping_preserves_forms_and_tables() -> None:
    from minh_harness.tools.env_tools import _strip_html_noise

    noisy = (
        "<html><head><style>" + ("body{color:red;}" * 300) + "</style></head>"
        "<body><script>" + ("console.log(1);" * 300) + "</script>"
        "<form action='/save'><input name='x' value='1'></form>"
        "<table><tr><td>OK</td></tr></table></body></html>"
    )
    cleaned = _strip_html_noise(noisy)
    assert "<style>" not in cleaned
    assert "<script>" not in cleaned
    assert "<form action='/save'>" in cleaned
    assert "<table><tr><td>OK</td></tr></table>" in cleaned


@pytest.mark.asyncio
async def test_internal_deadline_timeout_exits_gracefully(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = LocalFakeEnvironment(tmp_path / "task_fs")
    monkeypatch.setenv("VNPTAI_API_KEY", "sk-deadline-test-123456")
    monkeypatch.setenv("VNPTAI_MODELS", "vnptai-hackathon-2026/v-swift")

    async def fake_timeout(*args: Any, **kwargs: Any) -> Any:
        raise TimeoutError("Task deadline exceeded while waiting for shared rate limit")

    monkeypatch.setattr(GatewayModelClient, "chat_completion", fake_timeout)

    logs_dir = tmp_path / "logs"
    agent = MinhAgent(
        logs_dir=logs_dir,
        model_name="openai/vnptai-hackathon-2026/v-swift",
        base_url="https://gateway.example.invalid/v1",
        model_api_key_name="VNPTAI_API_KEY",
        model_api_format="openai_chat_completions",
        deadline_sec=60.0,
    )
    context = AgentContext()
    await agent.setup(env)
    # Must NOT raise TimeoutError to Harbor
    await agent.run("Test instruction", env, context)

    traj = Trajectory.model_validate(
        json.loads((logs_dir / "trajectory.json").read_text(encoding="utf-8"))
    )
    assert any(
        s.source == "system" and (s.extra or {}).get("reason") == "deadline"
        for s in traj.steps
    )


@pytest.mark.asyncio
async def test_finish_reason_length_steers_agent_to_python_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = LocalFakeEnvironment(tmp_path / "task_fs")
    monkeypatch.setenv("VNPTAI_API_KEY", "sk-length-test-123456")
    monkeypatch.setenv("VNPTAI_MODELS", "vnptai-hackathon-2026/v-swift")

    turn = {"n": 0}
    seen_user_prompts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        for m in body["messages"]:
            if m.get("role") == "user" and isinstance(m.get("content"), str):
                seen_user_prompts.append(m["content"])
        turn["n"] += 1
        if turn["n"] == 1:
            return httpx.Response(
                200,
                json={
                    "id": "resp-trunc-1",
                    "model": body["model"],
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "length",
                            "message": {"role": "assistant", "content": "Long prose cut off..."},
                        }
                    ],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 4096},
                },
            )
        return httpx.Response(
            200,
            json={
                "id": "resp-trunc-2",
                "model": body["model"],
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": "Done.",
                            "tool_calls": [
                                {
                                    "id": "tc_done",
                                    "type": "function",
                                    "function": {
                                        "name": "finish_task",
                                        "arguments": json.dumps({"summary": "ok", "output_paths": []}),
                                    },
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 150, "completion_tokens": 20},
            },
        )

    real_async_client = httpx.AsyncClient

    def patched(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr("minh_harness.models.httpx.AsyncClient", patched)

    logs_dir = tmp_path / "logs"
    agent = MinhAgent(
        logs_dir=logs_dir,
        model_name="openai/vnptai-hackathon-2026/v-swift",
        base_url="https://gateway.example.invalid/v1",
        model_api_key_name="VNPTAI_API_KEY",
        model_api_format="openai_chat_completions",
    )
    await agent.setup(env)
    await agent.run("Solve constraints", env, AgentContext())
    assert turn["n"] == 2
    assert any("finish_reason=length" in p and "Python script" in p for p in seen_user_prompts)


def test_compaction_preserves_policy_pdf_and_xlsx_but_compacts_web_html() -> None:
    from minh_harness.agent import _compact_old_tool_outputs

    big_policy = "POLICY_RULE " * 300
    big_xlsx = "XLSX_CELLS " * 300
    big_html = "<html>" + ("DATA " * 500) + "</html>"

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "inst"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": "tc_pdf", "type": "function", "function": {"name": "read_pdf", "arguments": "{}"}},
                {"id": "tc_xlsx", "type": "function", "function": {"name": "inspect_xlsx", "arguments": "{}"}},
                {"id": "tc_web", "type": "function", "function": {"name": "web_request", "arguments": "{}"}},
            ],
        },
        {"role": "tool", "tool_call_id": "tc_pdf", "content": big_policy},
        {"role": "tool", "tool_call_id": "tc_xlsx", "content": big_xlsx},
        {"role": "tool", "tool_call_id": "tc_web", "content": big_html},
    ]
    # Add 4 newer tool results so the first 3 fall outside keep_recent_tools=4
    for i in range(4):
        messages.append(
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {"id": f"tc_new_{i}", "type": "function", "function": {"name": "run_command", "arguments": "{}"}}
                ],
            }
        )
        messages.append({"role": "tool", "tool_call_id": f"tc_new_{i}", "content": "ok"})

    changed = _compact_old_tool_outputs(messages, keep_recent_tools=4, max_old_chars=1000)
    assert changed is True
    # Policy PDF and XLSX MUST remain intact
    assert messages[3]["content"] == big_policy
    assert messages[4]["content"] == big_xlsx
    # Bulky web_request HTML MUST be compacted
    assert len(messages[5]["content"]) < 1100
    assert "compacted" in messages[5]["content"]


@pytest.mark.asyncio
async def test_web_request_save_to_downloads_binary_attachment_privately(tmp_path: Path) -> None:
    import http.server
    import threading
    from minh_harness.tools.env_tools import TaskEnvironmentTools

    binary_payload = b"%PDF-1.4\n\x00\x01binary-attachment-bytes"
    received_cookies: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            received_cookies.append(self.headers.get("Cookie", ""))
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.end_headers()
            self.wfile.write(binary_payload)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = LocalFakeEnvironment(tmp_path / "task_fs")
        secret_cookie = "session=attachment_secret_987654"
        cookie_path = env.root_dir / "app/.session"
        cookie_path.write_text(secret_cookie, encoding="utf-8")
        save_path = tmp_path / "downloaded.pdf"
        tools = TaskEnvironmentTools(env)

        res = await tools.execute(
            "web_request",
            {
                "url": f"http://127.0.0.1:{port}/files/doc.pdf",
                "method": "GET",
                "cookie_file": str(cookie_path),
                "save_to": str(save_path),
            },
        )
        assert res["ok"] is True
        assert res["size_bytes"] == len(binary_payload)
        assert save_path.read_bytes() == binary_payload
        assert received_cookies == [secret_cookie]
        assert secret_cookie not in json.dumps(res)
    finally:
        server.shutdown()
        server.server_close()


def test_secret_redactor_redacts_bare_session_tokens() -> None:
    from minh_harness.trajectory import SecretRedactor

    redactor = SecretRedactor()
    out = redactor.redact_text("Cookie content: session=7c3e91a5d28f and ok")
    assert "7c3e91a5d28f" not in out
    assert "session=[REDACTED]" in out


def test_gui_image_crop_zoom_and_grid_overlay(tmp_path: Path) -> None:
    from PIL import Image
    from minh_harness.tools.gui_x11 import _build_x11_type_command, prepare_gui_image

    png = tmp_path / "screen.png"
    Image.new("RGB", (1280, 800), color=(240, 240, 240)).save(png)

    grid_url, gw, gh, orig = prepare_gui_image(png, draw_grid=True)
    assert orig == (1280, 800)
    assert (gw, gh) == (1280, 800)
    assert grid_url.startswith("data:image/png;base64,")

    crop_url, cw, ch, _ = prepare_gui_image(png, crop_box=[100, 100, 300, 200])
    assert crop_url.startswith("data:image/png;base64,")
    # Small 200x100 crop should be upscaled for legibility
    assert cw > 200 and ch > 100

    vn_cmd = _build_x11_type_command("Quán cơm Kim Quỳnh")
    assert "xclip" in vn_cmd and "ctrl+v" in vn_cmd
    ascii_cmd = _build_x11_type_command("1250000")
    assert "xdotool type" in ascii_cmd


@pytest.mark.asyncio
async def test_desktop_api_adapter_openapi_discovery_token_privacy_and_action(
    tmp_path: Path,
) -> None:
    import http.server
    import io
    import threading
    from PIL import Image
    from minh_harness.tools.gui_desktop import DesktopApiGuiAdapter

    secret_token = "gui-secret-desktop-tok-999"
    buf = io.BytesIO()
    Image.new("RGB", (1280, 720), color=(255, 255, 255)).save(buf, format="PNG")
    png_bytes = buf.getvalue()

    seen_auth: list[str] = []
    seen_payloads: list[dict[str, Any]] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen_auth.append(self.headers.get("Authorization", ""))
            if self.path == "/openapi.json":
                spec = {
                    "paths": {
                        "/v1/action": {
                            "post": {
                                "requestBody": {
                                    "content": {
                                        "application/json": {
                                            "schema": {
                                                "type": "object",
                                                "properties": {
                                                    "type": {"type": "string"},
                                                    "x": {"type": "integer"},
                                                    "y": {"type": "integer"},
                                                },
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(spec).encode("utf-8"))
            elif self.path == "/v1/screenshot":
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.end_headers()
                self.wfile.write(png_bytes)
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self) -> None:
            seen_auth.append(self.headers.get("Authorization", ""))
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            seen_payloads.append(body)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"ok": True}).encode("utf-8"))

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = LocalFakeEnvironment(tmp_path / "task_fs")
        tok_path = env.root_dir / "app/.gui_token"
        tok_path.write_text(secret_token, encoding="utf-8")

        # Map /tmp/minh_desktop_screen.png cleanly in LocalFakeEnvironment
        class TmpAwareFakeEnv(LocalFakeEnvironment):
            async def download_file(self, source_path: str, target_path: Path | str) -> None:
                if source_path.startswith("/tmp/"):
                    shutil.copy2(source_path, target_path)
                else:
                    await super().download_file(source_path, target_path)

        env2 = TmpAwareFakeEnv(tmp_path / "task_fs")
        adapter = DesktopApiGuiAdapter(
            env2,
            base_url=f"http://127.0.0.1:{port}",
            token_file=str(tok_path),
        )
        shot = await adapter.screenshot(draw_grid=True)
        assert shot["ok"] is True
        assert shot["screen_size"] == [1280, 720]
        assert "discovered_action_schema" in shot
        assert secret_token not in json.dumps({k: v for k, v in shot.items() if k != "_image_attachments"})

        act = await adapter.action(action="click", x=400, y=300, capture_after=True)
        assert act["ok"] is True
        # OpenAPI schema used "type" discriminator; adapter must auto-detect it
        assert seen_payloads == [{"type": "click", "x": 400, "y": 300}]
        assert all(a == f"Bearer {secret_token}" for a in seen_auth)
        assert secret_token not in json.dumps({k: v for k, v in act.items() if k != "_image_attachments"})
    finally:
        server.shutdown()
        server.server_close()


def test_secret_redactor_redacts_gui_token() -> None:
    from minh_harness.trajectory import SecretRedactor

    redactor = SecretRedactor()
    out = redactor.redact_text("token is gui-d1-phieu-chi-tok here")
    assert "gui-d1-phieu-chi-tok" not in out
    assert "[REDACTED_GUI_TOKEN]" in out


@pytest.mark.asyncio
async def test_gui_compliance_blocks_credentials_and_non_gui_tools(tmp_path: Path) -> None:
    from minh_harness.agent import _detect_gui_mode
    from minh_harness.tools.env_tools import (
        TaskEnvironmentTools,
        get_tool_definitions_for_mode,
    )

    assert _detect_gui_mode("Use http://gui.local:8000 and /app/.gui_token") == "desktop"
    assert _detect_gui_mode("Screen DISPLAY=:99 with xdotool") == "x11"
    assert _detect_gui_mode("Edit /app/files/data.xlsx") == "none"

    desk_names = {t["function"]["name"] for t in get_tool_definitions_for_mode("desktop")}
    assert desk_names == {"desktop_screenshot", "desktop_action", "desktop_sequence", "write_text_file", "read_text_file", "finish_task"}
    x11_names = {t["function"]["name"] for t in get_tool_definitions_for_mode("x11")}
    assert x11_names == {"x11_screenshot", "x11_action", "write_text_file", "read_text_file", "finish_task"}

    env = LocalFakeEnvironment(tmp_path / "task_fs")
    tools = TaskEnvironmentTools(env, gui_mode="desktop")
    for secret_path in ("/app/.gui_token", "/app/.session"):
        res = await tools.execute("read_text_file", {"path": secret_path})
        assert res["ok"] is False
        assert "Access denied" in res["error"]

    for forbidden in ("web_request", "run_command"):
        args = {"url": "http://erp.local:8080/"} if forbidden == "web_request" else {"command": "ls"}
        res = await tools.execute(forbidden, args)
        assert res["ok"] is False
        assert "GUI-only compliance block" in res["error"]


def test_desktop_default_discriminator_is_type_without_openapi(tmp_path: Path) -> None:
    from minh_harness.tools.gui_desktop import DesktopApiGuiAdapter, _detect_action_key_name

    assert _detect_action_key_name(None) == "type"
    adapter = DesktopApiGuiAdapter(LocalFakeEnvironment(tmp_path / "t"))
    assert adapter._build_payload(action="key", key="Tab") == {"type": "key", "keys": ["tab"]}
    assert adapter._build_payload(action="key", key="ctrl+f") == {"type": "key", "keys": ["ctrl", "f"]}
    assert adapter._build_payload(action="key", keys=["Control_L", "minus"]) == {
        "type": "key",
        "keys": ["ctrl", "-"],
    }
    assert adapter._build_payload(action="scroll") == {
        "type": "scroll",
        "x": 640,
        "y": 360,
        "dy": 5,
    }
    assert adapter._build_payload(action="scroll", delta_y=300) == {
        "type": "scroll",
        "x": 640,
        "y": 360,
        "dy": 10,
    }
    assert adapter._build_payload(action="scroll", delta_y=-300) == {
        "type": "scroll",
        "x": 640,
        "y": 360,
        "dy": -10,
    }
    assert adapter._build_payload(action="drag", x=10, y=20, end_x=100, end_y=200) == {
        "type": "drag",
        "x": 10,
        "y": 20,
        "to_x": 100,
        "to_y": 200,
    }


@pytest.mark.asyncio
async def test_desktop_400_payload_not_repeated_and_local_drag_validation(tmp_path: Path) -> None:
    import http.server
    import threading
    from minh_harness.tools.gui_desktop import DesktopApiGuiAdapter

    post_count = {"n": 0}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:
            post_count["n"] += 1
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps({"error": {"code": "invalid_action", "message": "bad action"}}).encode("utf-8")
            )

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = LocalFakeEnvironment(tmp_path / "task_fs")
        tok = env.root_dir / "app/.gui_token"
        tok.write_text("gui-test-tok-123", encoding="utf-8")
        adapter = DesktopApiGuiAdapter(env, base_url=f"http://127.0.0.1:{port}", token_file=str(tok))

        # Incomplete drag must fail locally without hitting server
        bad_drag = await adapter.action(action="drag", x=10, y=20, capture_after=False)
        assert bad_drag["ok"] is False
        assert "Local validation failed" in bad_drag["error"]
        assert post_count["n"] == 0

        # First rejected HTTP 400 hits server once; identical repeat is blocked locally
        r1 = await adapter.action(action="click", x=5, y=5, capture_after=False)
        assert r1["ok"] is False and r1["status_code"] == 400
        assert post_count["n"] == 1

        r2 = await adapter.action(action="click", x=5, y=5, capture_after=False)
        assert r2["ok"] is False
        assert "blocked locally" in r2["error"]
        assert post_count["n"] == 1  # Server NOT hit a second time!
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.asyncio
async def test_multiple_successful_tabs_not_counted_as_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from minh_harness.tools.env_tools import TaskEnvironmentTools

    env = LocalFakeEnvironment(tmp_path / "task_fs")
    monkeypatch.setenv("VNPTAI_API_KEY", "sk-tab-test-123456")
    monkeypatch.setenv("VNPTAI_MODELS", "vnptai-hackathon-2026/v-pro,vnptai-hackathon-2026/v-swift")

    async def fake_execute(self: Any, tool_name: str, arguments: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        if tool_name == "desktop_action":
            return {"ok": True, "action": arguments["action"], "screen_changed": True, "screen_hash": f"h_{arguments}"}
        if tool_name == "finish_task":
            return {"ok": True, "finished": True, "summary": "done", "output_paths": []}
        return {"ok": True}

    monkeypatch.setattr(TaskEnvironmentTools, "execute", fake_execute)

    turn = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        turn["n"] += 1
        body = json.loads(request.content.decode("utf-8"))
        if turn["n"] <= 6:
            tc = {"id": f"tc_{turn['n']}", "type": "function", "function": {"name": "desktop_action", "arguments": json.dumps({"action": "key", "keys": ["Tab"]})}}
        else:
            tc = {"id": f"tc_{turn['n']}", "type": "function", "function": {"name": "finish_task", "arguments": json.dumps({"summary": "ok", "output_paths": []})}}
        return httpx.Response(
            200,
            json={
                "id": f"resp-tab-{turn['n']}",
                "model": body["model"],
                "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": "", "tool_calls": [tc]}}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 10},
            },
        )

    real_client = httpx.AsyncClient
    monkeypatch.setattr("minh_harness.models.httpx.AsyncClient", lambda *a, **kw: real_client(*a, transport=httpx.MockTransport(handler), **kw))

    agent = MinhAgent(
        logs_dir=tmp_path / "logs",
        model_name="openai/vnptai-hackathon-2026/v-swift",
        base_url="https://gw.example.invalid/v1",
        model_api_key_name="VNPTAI_API_KEY",
        model_api_format="openai_chat_completions",
    )
    ctx = AgentContext()
    await agent.setup(env)
    await agent.run("Desktop task at http://gui.local:8000 using /app/.gui_token", env, ctx)

    assert turn["n"] == 7  # All 6 Tabs ran + finish_task without premature stop
    assert ctx.metadata["termination_status"] == "completed"


@pytest.mark.asyncio
async def test_true_no_progress_loop_stops_with_no_progress_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from minh_harness.tools.env_tools import TaskEnvironmentTools

    env = LocalFakeEnvironment(tmp_path / "task_fs")
    monkeypatch.setenv("VNPTAI_API_KEY", "sk-stall-test-123456")
    monkeypatch.setenv("VNPTAI_MODELS", "vnptai-hackathon-2026/v-pro")

    async def fake_execute(self: Any, tool_name: str, arguments: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        return {"ok": True, "action": "click", "screen_changed": False, "screen_hash": "same_hash"}

    monkeypatch.setattr(TaskEnvironmentTools, "execute", fake_execute)

    turn = {"n": 0}
    saw_warning = {"flag": False}

    def handler(request: httpx.Request) -> httpx.Response:
        turn["n"] += 1
        body = json.loads(request.content.decode("utf-8"))
        for m in body["messages"]:
            if m.get("role") == "user" and isinstance(m.get("content"), str) and "Change strategy now" in m["content"]:
                saw_warning["flag"] = True
        tc = {"id": f"tc_{turn['n']}", "type": "function", "function": {"name": "desktop_action", "arguments": json.dumps({"action": "click", "x": 200 + turn["n"], "y": 280})}}
        return httpx.Response(
            200,
            json={
                "id": f"resp-stall-{turn['n']}",
                "model": body["model"],
                "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": "", "tool_calls": [tc]}}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 10},
            },
        )

    real_client = httpx.AsyncClient
    monkeypatch.setattr("minh_harness.models.httpx.AsyncClient", lambda *a, **kw: real_client(*a, transport=httpx.MockTransport(handler), **kw))

    agent = MinhAgent(
        logs_dir=tmp_path / "logs",
        model_name="openai/vnptai-hackathon-2026/v-pro",
        base_url="https://gw.example.invalid/v1",
        model_api_key_name="VNPTAI_API_KEY",
        model_api_format="openai_chat_completions",
    )
    ctx = AgentContext()
    await agent.setup(env)
    await agent.run("Desktop task at http://gui.local:8000 using /app/.gui_token", env, ctx)

    assert saw_warning["flag"] is True
    assert turn["n"] == 8
    assert ctx.metadata["termination_status"] == "no_progress"


def test_document_completeness_general_checks_without_hardcoding() -> None:
    from minh_harness.gui_state import evaluate_document_completeness, merge_gui_progress

    observed = {"hash_top", "hash_mid", "hash_bot"}
    progress: dict[str, Any] = {}

    # 1. Seen only sections 2..4 without start_of_document -> must NOT allow policy_read=True
    ok, comp, _ = merge_gui_progress(
        progress,
        {
            "evidence_screen_hash": "hash_bot",
            "start_of_document": False,
            "end_of_document": True,
            "policy_read": True,
            "policy_sections": [
                {"heading": "Điều 2", "summary": "Quy tắc A", "screen_hash": "hash_mid"},
                {"heading": "Điều 3", "summary": "Quy tắc B", "screen_hash": "hash_bot"},
            ],
        },
        last_screen_hash="hash_bot",
        observed_hashes=observed,
    )
    assert ok is True
    assert comp is not None and comp.complete is False
    assert progress["policy_read"] is False
    assert 1 in comp.missing_section_numbers

    # 2. Forged/unobserved screen_hash in policy_sections must be rejected
    res_forged = evaluate_document_completeness(
        {
            "start_of_document": True,
            "end_of_document": True,
            "policy_sections": [
                {"heading": "Section 1", "summary": "Intro", "screen_hash": "unseen_hash"}
            ],
        },
        observed,
    )
    assert res_forged.complete is False
    assert any("unobserved screen_hash" in i for i in res_forged.issues)

    # 3. Cross-reference to an unobserved section ("Điều 4") must be flagged
    res_ref = evaluate_document_completeness(
        {
            "start_of_document": True,
            "end_of_document": True,
            "policy_sections": [
                {"heading": "Điều 1", "summary": "Áp dụng theo Điều 4", "screen_hash": "hash_top"},
                {"heading": "Điều 2", "summary": "Chi tiết", "screen_hash": "hash_bot"},
            ],
        },
        observed,
    )
    assert res_ref.complete is False
    assert 4 in res_ref.missing_section_numbers

    # 4. Complete contiguous sections from start to end with valid hashes -> passes!
    ok2, comp2, _ = merge_gui_progress(
        progress,
        {
            "evidence_screen_hash": "hash_top",
            "start_of_document": True,
            "policy_read": True,
            "policy_sections": [
                {"heading": "Điều 1", "summary": "Phạm vi", "screen_hash": "hash_top"},
            ],
        },
        last_screen_hash="hash_top",
        observed_hashes=observed,
    )
    assert ok2 is True
    assert comp2 is not None and comp2.complete is True
    assert progress["policy_read"] is True
    assert comp2.observed_section_numbers == [1, 2, 3]


@pytest.mark.asyncio
async def test_probe_policy_mode_separates_probe_status_from_business_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from minh_harness.tools.env_tools import TaskEnvironmentTools

    env = LocalFakeEnvironment(tmp_path / "task_fs")
    monkeypatch.setenv("VNPTAI_API_KEY", "sk-probe-test-123456")
    monkeypatch.setenv("VNPTAI_MODELS", "vnptai-hackathon-2026/v-pro")

    async def fake_execute(self: Any, tool_name: str, arguments: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        if tool_name == "desktop_screenshot":
            return {"ok": True, "screen_size": [1280, 720], "screen_hash": "h_pdf_1", "screen_changed": True}
        if tool_name == "finish_task":
            return {"ok": True, "finished": True, "summary": "done", "output_paths": []}
        return {"ok": True}

    monkeypatch.setattr(TaskEnvironmentTools, "execute", fake_execute)

    turn = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        turn["n"] += 1
        body = json.loads(request.content.decode("utf-8"))
        if turn["n"] == 1:
            tc = {"id": "tc_1", "type": "function", "function": {"name": "desktop_screenshot", "arguments": json.dumps({"draw_grid": True})}}
        elif turn["n"] == 2:
            # Premature finish without start_of_document -> must be rejected by probe_policy!
            tc = {
                "id": "tc_2",
                "type": "function",
                "function": {
                    "name": "finish_task",
                    "arguments": json.dumps({
                        "summary": "tried early",
                        "gui_progress": {
                            "evidence_screen_hash": "h_pdf_1",
                            "end_of_document": True,
                            "policy_read": True,
                            "policy_sections": [{"heading": "Mục 2", "summary": "rule", "screen_hash": "h_pdf_1"}],
                        },
                    }),
                },
            }
        else:
            # Complete observation with Mục 1 + start_of_document=True -> accepted as probe_completed
            tc = {
                "id": "tc_3",
                "type": "function",
                "function": {
                    "name": "finish_task",
                    "arguments": json.dumps({
                        "summary": "policy read completely",
                        "gui_progress": {
                            "evidence_screen_hash": "h_pdf_1",
                            "start_of_document": True,
                            "end_of_document": True,
                            "policy_read": True,
                            "policy_sections": [{"heading": "Mục 1", "summary": "scope", "screen_hash": "h_pdf_1"}],
                        },
                    }),
                },
            }
        return httpx.Response(
            200,
            json={
                "id": f"resp-probe-{turn['n']}",
                "model": body["model"],
                "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": "", "tool_calls": [tc]}}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 10},
            },
        )

    real_client = httpx.AsyncClient
    monkeypatch.setattr("minh_harness.models.httpx.AsyncClient", lambda *a, **kw: real_client(*a, transport=httpx.MockTransport(handler), **kw))

    agent = MinhAgent(
        logs_dir=tmp_path / "logs",
        model_name="openai/vnptai-hackathon-2026/v-pro",
        base_url="https://gw.example.invalid/v1",
        model_api_key_name="VNPTAI_API_KEY",
        model_api_format="openai_chat_completions",
        run_mode="probe_policy",
    )
    ctx = AgentContext()
    await agent.setup(env)
    await agent.run("Probe policy at http://gui.local:8000 using /app/.gui_token", env, ctx)

    assert turn["n"] == 3  # Turn 2 was rejected; Turn 3 succeeded
    assert ctx.metadata["run_mode"] == "probe_policy"
    assert ctx.metadata["termination_status"] == "probe_completed"
    assert ctx.metadata["business_task_status"] == "not_run_probe_only"


@pytest.mark.asyncio
async def test_scroll_oscillation_caught_even_when_screen_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from minh_harness.tools.env_tools import TaskEnvironmentTools

    env = LocalFakeEnvironment(tmp_path / "task_fs")
    monkeypatch.setenv("VNPTAI_API_KEY", "sk-osc-test-123456")
    monkeypatch.setenv("VNPTAI_MODELS", "vnptai-hackathon-2026/v-pro")

    async def fake_execute(self: Any, tool_name: str, arguments: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        # Simulate oscillating scroll where screen_changed is True on every single step
        return {
            "ok": True,
            "action": "scroll",
            "screen_changed": True,
            "screen_hash": f"h_{arguments.get('dy')}",
        }

    monkeypatch.setattr(TaskEnvironmentTools, "execute", fake_execute)

    turn = {"n": 0}
    saw_scroll_warn = {"flag": False}
    saw_progress_nudge = {"flag": False}

    def handler(request: httpx.Request) -> httpx.Response:
        turn["n"] += 1
        body = json.loads(request.content.decode("utf-8"))
        for m in body["messages"]:
            if m.get("role") == "user" and isinstance(m.get("content"), str):
                if "5 consecutive scroll/drag actions" in m["content"]:
                    saw_scroll_warn["flag"] = True
                if "Reminder: pass `gui_progress`" in m["content"]:
                    saw_progress_nudge["flag"] = True
        dy = 5 if turn["n"] % 2 == 1 else -5
        tc = {
            "id": f"tc_osc_{turn['n']}",
            "type": "function",
            "function": {
                "name": "desktop_action",
                "arguments": json.dumps({"action": "scroll", "x": 640, "y": 400, "dy": dy}),
            },
        }
        return httpx.Response(
            200,
            json={
                "id": f"resp-osc-{turn['n']}",
                "model": body["model"],
                "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": "", "tool_calls": [tc]}}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 10},
            },
        )

    real_client = httpx.AsyncClient
    monkeypatch.setattr("minh_harness.models.httpx.AsyncClient", lambda *a, **kw: real_client(*a, transport=httpx.MockTransport(handler), **kw))

    agent = MinhAgent(
        logs_dir=tmp_path / "logs",
        model_name="openai/vnptai-hackathon-2026/v-pro",
        base_url="https://gw.example.invalid/v1",
        model_api_key_name="VNPTAI_API_KEY",
        model_api_format="openai_chat_completions",
    )
    ctx = AgentContext()
    await agent.setup(env)
    await agent.run("Desktop task at http://gui.local:8000 using /app/.gui_token", env, ctx)

    assert saw_progress_nudge["flag"] is True
    assert saw_scroll_warn["flag"] is True
    assert turn["n"] == 10
    assert ctx.metadata["termination_status"] == "no_progress"


def test_three_domain_gui_state_separation_and_readiness() -> None:
    from minh_harness.gui_state import (
        evaluate_document_completeness,
        evaluate_task_gui_readiness,
        merge_gui_progress,
    )

    observed = {"h_pol_1", "h_pol_2", "h_list_1", "h_ev_1", "h_saved_1"}
    state: dict[str, Any] = {}

    # 1. Policy read complete + unviewed list pages -> policy MUST remain complete!
    ok, comp, _ = merge_gui_progress(
        state,
        {
            "evidence_screen_hash": "h_list_1",
            "policy": {
                "start_of_document": True,
                "end_of_document": True,
                "read_complete": True,
                "sections": [
                    {"heading": "Điều 1", "summary": "Scope", "screen_hash": "h_pol_1"},
                    {"heading": "Điều 2", "summary": "Limit", "screen_hash": "h_pol_2"},
                ],
            },
            "list_survey": {
                "pages_viewed": ["1/3"],
                "unviewed_pages": ["2/3", "3/3"],
                "in_scope_records": ["PC-101", "PC-102"],
            },
        },
        last_screen_hash="h_list_1",
        observed_hashes=observed,
    )
    assert ok is True
    assert comp is not None and comp.complete is True
    assert state["policy"]["read_complete"] is True
    assert state["policy_read"] is True

    # 3. Unviewed pages & unprocessed records MUST block task completion
    readiness = evaluate_task_gui_readiness(state, observed)
    assert readiness.policy_complete is True
    assert readiness.list_survey_complete is False
    assert readiness.all_records_confirmed is False
    assert readiness.ready_to_finish is False

    # 4. Claiming saved_confirmed=True without observed saved_screen_hash MUST be rejected
    merge_gui_progress(
        state,
        {
            "evidence_screen_hash": "h_ev_1",
            "record_processing": {
                "records": {
                    "PC-101": {
                        "evidence_checked": True,
                        "evidence_screen_hash": "h_ev_1",
                        "decision": "REJECT:VUOT_HAN_MUC",
                        "saved_confirmed": True,
                        "saved_screen_hash": "unseen_fake_hash",
                    }
                }
            },
        },
        last_screen_hash="h_ev_1",
        observed_hashes=observed,
    )
    assert state["record_processing"]["records"]["PC-101"]["saved_confirmed"] is False

    # Now confirm with real post-save screenshot hash -> PC-101 confirmed, PC-102 still pending
    merge_gui_progress(
        state,
        {
            "evidence_screen_hash": "h_saved_1",
            "list_survey": {
                "pages_viewed": ["1/3", "2/3", "3/3"],
                "unviewed_pages": [],
                "in_scope_records": ["PC-101", "PC-102"],
            },
            "record_processing": {
                "records": {
                    "PC-101": {
                        "evidence_checked": True,
                        "evidence_screen_hash": "h_ev_1",
                        "decision": "REJECT:VUOT_HAN_MUC",
                        "saved_confirmed": True,
                        "saved_screen_hash": "h_saved_1",
                    }
                }
            },
        },
        last_screen_hash="h_saved_1",
        observed_hashes=observed,
    )
    assert state["record_processing"]["records"]["PC-101"]["saved_confirmed"] is True
    r2 = evaluate_task_gui_readiness(state, observed)
    assert r2.list_survey_complete is True
    assert r2.confirmed_records == ["PC-101"]
    assert r2.unconfirmed_records == ["PC-102"]
    assert r2.ready_to_finish is False

    # 2. Incomplete policy MUST block record confirmation even if hashes exist
    bad_policy_state = {
        **state,
        "policy": {**state["policy"], "end_of_document": False},
    }
    assert evaluate_document_completeness(bad_policy_state, observed).complete is False
    r_bad = evaluate_task_gui_readiness(bad_policy_state, observed)
    assert r_bad.policy_complete is False
    assert r_bad.ready_to_finish is False
    assert "PC-101" in r_bad.unconfirmed_records


@pytest.mark.asyncio
async def test_inspect_xlsx_export_json_and_write_xlsx_numeric_preservation(tmp_path: Path) -> None:
    import openpyxl
    from minh_harness.tools.env_tools import TaskEnvironmentTools

    env = LocalFakeEnvironment(tmp_path / "task_fs")
    src_dir = env.root_dir / "app" / "files"
    src_dir.mkdir(parents=True, exist_ok=True)
    wb_in = openpyxl.Workbook()
    ws_in = wb_in.active
    ws_in.title = "Chấm công"
    ws_in.append(["Mã NV", "Công"])
    ws_in.append(["NV301", 22])
    wb_in.save(src_dir / "cham_cong.xlsx")
    wb_in.close()

    tools = TaskEnvironmentTools(env)

    # Guard: cannot export JSON into protected /app/files/
    bad_exp = await tools.execute(
        "inspect_xlsx",
        {"path": "/app/files/cham_cong.xlsx", "export_json_path": "/app/files/dump.json"},
    )
    assert bad_exp["ok"] is False

    # Valid export to /tmp/in.json
    exp_res = await tools.execute(
        "inspect_xlsx",
        {"path": "/app/files/cham_cong.xlsx", "export_json_path": "/tmp/in.json"},
    )
    assert exp_res["ok"] is True
    assert exp_res["exported_json_path"] == "/tmp/in.json"
    exported = json.loads((env.root_dir / "tmp" / "in.json").read_text(encoding="utf-8"))
    assert exported["sheets"]["Chấm công"]["rows"][1] == ["NV301", 22]

    # Write computed output JSON and convert to new .xlsx via write_xlsx
    (env.root_dir / "tmp").mkdir(parents=True, exist_ok=True)
    (env.root_dir / "tmp" / "out.json").write_text(
        json.dumps(
            [
                {
                    "Mã NV": "NV301",
                    "Lương theo công": 15000000,
                    "Làm thêm": 1200000,
                    "Phụ cấp": 500000,
                    "Khấu trừ": 0,
                    "Thực lĩnh": 16700000,
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    wr_res = await tools.execute(
        "write_xlsx",
        {"target_path": "/app/output/bang_luong.xlsx", "from_json_path": "/tmp/out.json"},
    )
    assert wr_res["ok"] is True
    assert wr_res["rows_written"] == 2

    wb_out = openpyxl.load_workbook(env.root_dir / "app" / "output" / "bang_luong.xlsx")
    ws_out = wb_out.active
    assert ws_out["A1"].value == "Mã NV"
    assert ws_out["F1"].value == "Thực lĩnh"
    assert ws_out["A2"].value == "NV301"
    assert ws_out["F2"].value == 16700000
    assert isinstance(ws_out["F2"].value, int)
    wb_out.close()


@pytest.mark.asyncio
async def test_truncated_tool_call_on_finish_reason_length_is_blocked_and_steered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VNPTAI_API_KEY", "test-only-key")
    monkeypatch.setenv("VNPTAI_MODELS", "vnptai-hackathon-2026/v-swift")
    env = LocalFakeEnvironment(tmp_path / "task_fs")
    (env.root_dir / "app" / "output").mkdir(parents=True, exist_ok=True)

    turn = {"n": 0}
    saw_trunc_feedback = {"flag": False}

    def handler(request: httpx.Request) -> httpx.Response:
        turn["n"] += 1
        body = json.loads(request.content.decode("utf-8"))
        for m in body["messages"]:
            if m.get("role") == "tool" and "finish_reason=length" in str(m.get("content", "")):
                saw_trunc_feedback["flag"] = True

        if turn["n"] == 1:
            # Reproduce exact d2.bang-cong-luong.s0100 S10 gateway behavior:
            # finish_reason="length" with truncated/empty arguments on run_command
            return httpx.Response(
                200,
                json={
                    "id": "resp-trunc-tc-1",
                    "model": body["model"],
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "length",
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "tc_trunc_1",
                                        "type": "function",
                                        "function": {"name": "run_command", "arguments": "{}"},
                                    }
                                ],
                            },
                        }
                    ],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 4096},
                },
            )
        if turn["n"] == 2:
            return httpx.Response(
                200,
                json={
                    "id": "resp-write-2",
                    "model": body["model"],
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "tool_calls",
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "tc_write_2",
                                        "type": "function",
                                        "function": {
                                            "name": "write_xlsx",
                                            "arguments": json.dumps(
                                                {
                                                    "target_path": "/app/output/bang_luong.xlsx",
                                                    "sheets": [
                                                        {
                                                            "name": "Sheet1",
                                                            "headers": ["Mã NV", "Thực lĩnh"],
                                                            "rows": [["NV301", 16700000]],
                                                        }
                                                    ],
                                                }
                                            ),
                                        },
                                    }
                                ],
                            },
                        }
                    ],
                    "usage": {"prompt_tokens": 120, "completion_tokens": 60},
                },
            )
        return httpx.Response(
            200,
            json={
                "id": "resp-fin-3",
                "model": body["model"],
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "tc_fin_3",
                                    "type": "function",
                                    "function": {
                                        "name": "finish_task",
                                        "arguments": json.dumps(
                                            {
                                                "summary": "Done",
                                                "output_paths": ["/app/output/bang_luong.xlsx"],
                                            }
                                        ),
                                    },
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 140, "completion_tokens": 30},
            },
        )

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        "minh_harness.models.httpx.AsyncClient",
        lambda *a, **kw: real_client(*a, transport=httpx.MockTransport(handler), **kw),
    )

    agent = MinhAgent(
        logs_dir=tmp_path / "logs",
        model_name="openai/vnptai-hackathon-2026/v-swift",
        base_url="https://gw.example.invalid/v1",
        model_api_key_name="VNPTAI_API_KEY",
        model_api_format="openai_chat_completions",
    )
    ctx = AgentContext()
    await agent.setup(env)
    await agent.run("Create /app/output/bang_luong.xlsx", env, ctx)

    assert saw_trunc_feedback["flag"] is True
    assert ctx.metadata["termination_status"] == "completed"
    assert (env.root_dir / "app" / "output" / "bang_luong.xlsx").exists()


@pytest.mark.asyncio
async def test_web_request_save_tables_json_parses_large_html_tables(tmp_path: Path) -> None:
    import http.server
    import threading
    from minh_harness.tools.env_tools import TaskEnvironmentTools

    html_page = (
        "<html><body><table border='1'>"
        "<tr><th>Mã đơn</th><th>Số tiền</th></tr>"
        + "".join(
            f"<tr><td><a href='/admin/orders/DH-{i}'>DH-{i}</a></td><td>1.000.000 ₫</td></tr>"
            for i in range(1, 305)
        )
        + "</table></body></html>"
    ).encode("utf-8")

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html_page)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = LocalFakeEnvironment(tmp_path / "task_fs")
        tools = TaskEnvironmentTools(env)

        # Guard: cannot write into /app/files/
        bad = await tools.execute(
            "web_request",
            {
                "url": f"http://127.0.0.1:{port}/orders",
                "cookie_file": "",
                "save_tables_json": "/app/files/bad.json",
            },
        )
        assert bad["ok"] is False

        out_tables = tmp_path / "parsed_tables.json"
        res = await tools.execute(
            "web_request",
            {
                "url": f"http://127.0.0.1:{port}/orders",
                "cookie_file": "",
                "save_tables_json": str(out_tables),
            },
        )
        assert res["ok"] is True
        assert res["tables_summary"][0]["row_count"] == 304
        # Body preview must be capped tightly (<= 2100 chars) when tables are already saved to JSON
        assert len(res["body"]) <= 2100
        saved = json.loads(out_tables.read_text(encoding="utf-8"))
        assert len(saved) == 1
        assert saved[0]["headers"] == ["Mã đơn", "Số tiền"]
        assert saved[0]["rows"][0] == ["DH-1", "1.000.000 ₫"]
        assert saved[0]["links"][0] == ["/admin/orders/DH-1"]
    finally:
        server.shutdown()


@pytest.mark.asyncio
async def test_post_pdf_policy_routing_switches_to_v_pro_low_reasoning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VNPTAI_API_KEY", "test-only-key")
    monkeypatch.setenv(
        "VNPTAI_MODELS",
        "vnptai-hackathon-2026/v-swift,vnptai-hackathon-2026/v-pro",
    )
    env = LocalFakeEnvironment(tmp_path / "task_fs")
    (env.root_dir / "app" / "output" / "answer.json").write_text('{"ok": 1}', encoding="utf-8")

    # Create a minimal valid 1-page PDF and a small data file
    import pypdf

    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=200, height=200)
    pdf_path = env.root_dir / "app" / "files" / "policy.pdf"
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    with open(pdf_path, "wb") as pf:
        writer.write(pf)
    (env.root_dir / "app" / "files" / "data.txt").write_text("sample", encoding="utf-8")

    seen_payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_payloads.append(body)
        if len(seen_payloads) == 1:
            tc = {
                "id": "tc_pdf",
                "type": "function",
                "function": {
                    "name": "read_pdf",
                    "arguments": json.dumps({"path": "/app/files/policy.pdf"}),
                },
            }
        elif len(seen_payloads) == 2:
            tc = {
                "id": "tc_data",
                "type": "function",
                "function": {
                    "name": "read_text_file",
                    "arguments": json.dumps({"path": "/app/files/data.txt"}),
                },
            }
        else:
            tc = {
                "id": "tc_fin",
                "type": "function",
                "function": {
                    "name": "finish_task",
                    "arguments": json.dumps(
                        {"summary": "Done", "output_paths": ["/app/output/answer.json"]}
                    ),
                },
            }
        return httpx.Response(
            200,
            json={
                "id": f"resp-{len(seen_payloads)}",
                "model": body["model"],
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls",
                        "message": {"role": "assistant", "content": "", "tool_calls": [tc]},
                    }
                ],
                "usage": {"prompt_tokens": 80, "completion_tokens": 20},
            },
        )

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        "minh_harness.models.httpx.AsyncClient",
        lambda *a, **kw: real_client(*a, transport=httpx.MockTransport(handler), **kw),
    )

    agent = MinhAgent(
        logs_dir=tmp_path / "logs",
        model_name="openai/vnptai-hackathon-2026/v-swift",
        base_url="https://gw.example.invalid/v1",
        model_api_key_name="VNPTAI_API_KEY",
        model_api_format="openai_chat_completions",
    )
    ctx = AgentContext()
    await agent.setup(env)
    await agent.run("Read /app/files/policy.pdf and output /app/output/answer.json", env, ctx)

    assert len(seen_payloads) == 3
    # Turn 1 (read_pdf) and Turn 2 (initial data fetch) stay on fast v-swift (66.7K TPM bucket)
    assert seen_payloads[0]["model"] == "vnptai-hackathon-2026/v-swift"
    assert "reasoning_effort" not in seen_payloads[0]
    assert seen_payloads[1]["model"] == "vnptai-hackathon-2026/v-swift"
    assert "reasoning_effort" not in seen_payloads[1]
    # Turn 3 (policy synthesis after both PDF and data are loaded) switches to v-pro (53.3K TPM bucket)
    assert seen_payloads[2]["model"] == "vnptai-hackathon-2026/v-pro"
    assert seen_payloads[2]["reasoning_effort"] == "low"
