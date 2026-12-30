# Minh Track 2 Harness (`minh_harness`)

Baseline Harbor `0.27.0` agent harness for VNPT AI Hackathon 2026 Track 2, structured and packaged for Round 2 container constraints.

## Package Structure

- `submission.json`: Entry point `minh_harness.agent:MinhAgent`.
- `Dockerfile`: `linux/amd64`, Python `3.12-slim-bookworm`, `harbor==0.27.0`, explicit `WORKDIR /harness`, no `VOLUME`, compatible with `--user 65534:65534`, `--read-only`, 2 vCPU, and 4 GB RAM.
- `requirements.txt`: Pinned offline runtime dependencies (`harbor==0.27.0`, `httpx==0.29.0`, `openpyxl==3.1.5`, `et-xmlfile==2.0.0`).
- `minh_harness/agent.py`: `MinhAgent(BaseAgent)` lifecycle, deadline management, and agent loop (`instruction -> observe -> model -> tools -> verify -> finish`).
- `minh_harness/models.py`: Gateway OpenAI Chat Completions client (`stream: false`) reading strictly from `self.model_connection` and `VNPTAI_MODELS`, with shared RPM/TPM/concurrency limiter (30 RPM, 300k TPM, 5 concurrent), per-request timeout, task deadline, and bounded retries.
- `minh_harness/tools/env_tools.py`: All task interactions strictly through `environment.exec`, `environment.download_file`, and `environment.upload_file`. Includes offline file & XLSX inspection/editing (`openpyxl` runs in the harness container; no runtime network installs in the task container).
- `minh_harness/trajectory.py`: Harbor ATIF-v1.8 validated `trajectory.json` recorder with atomic writes after every step, `response_id` preservation, and secret redaction.
- `minh_harness/verify.py`: Automated post-action output verification (`exists`, non-empty, XLSX/JSON/CSV validity) before task exit.

## Current Baseline Scope & Limitations

- **Supported in baseline:** File and XLSX tasks via `environment.exec`, `download_file`, and `upload_file` (offline `openpyxl` inspection and cell-level editing preserving untouched cells and sheets).
- **Not yet implemented in baseline:**
  - Dedicated Web app helper adapter (beyond `run_command` / `curl` inside the task container).
  - GUI Desktop API (`http://gui.local:8000`) screenshot/mouse/keyboard adapter.
  - GUI X11 (`DISPLAY=:99`, `import`/`xdotool`) screenshot/mouse/keyboard adapter.

## Build & Round-2 Container Import Check

Run from `submission/`:

```bash
docker build --platform linux/amd64 -t minh-harness:v1 .

docker run --rm --network none --read-only --user 65534:65534 \
  --tmpfs /tmp:size=1g --tmpfs /work:size=1g -e HOME=/work \
  --cap-drop ALL --security-opt no-new-privileges --memory 4g --cpus 2 \
  -e LITELLM_LOCAL_MODEL_COST_MAP=True --entrypoint python minh-harness:v1 -c "
import importlib, importlib.metadata, platform
from harbor.agents.base import BaseAgent
m, c = 'minh_harness.agent:MinhAgent'.split(':')
cls = getattr(importlib.import_module(m), c)
assert issubclass(cls, BaseAgent)
assert platform.python_version_tuple()[:2] == ('3', '12')
assert importlib.metadata.version('harbor') == '0.27.0'
print('OK', platform.python_version(), 'harbor', importlib.metadata.version('harbor'))
"

docker image inspect -f '{{.Architecture}} {{.Config.WorkingDir}} {{json .Config.Volumes}}' minh-harness:v1
```

## Running with Starter Kit (`track2`)

Use a working copy of the kit under `work/` (keep reference `extracted/kit/` unmodified), create `.env.team` with `VNPTAI_API_KEY`, `VNPTAI_BASE_URL`, and `VNPTAI_MODELS` (never commit `.env.team`), and add `submission/` to `PYTHONPATH`:

```bash
# 1. Verify Docker, images, and gateway
track2 doctor

# 2. Verify grading pipeline with oracle
track2 run -p tasks/examples/d2.tra-nhieu-ma.s0004 -a oracle -n 1

# 3. Run MinhAgent on the example task
PYTHONPATH=/path/to/Agentix/submission track2 run \
  -p tasks/examples/d2.tra-nhieu-ma.s0004 \
  --agent-import-path minh_harness.agent:MinhAgent -n 1
```
