# Minh Harness

**Autonomous AI Agent Harness for Reliable Task Execution**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Harbor](https://img.shields.io/badge/Harbor-0.27.0-2496ED?style=for-the-badge)
![Docker](https://img.shields.io/badge/Docker-Containerized-2496ED?style=for-the-badge&logo=docker&logoColor=white)
![Version](https://img.shields.io/badge/Version-0.1.0-8B5CF6?style=for-the-badge)
![Status](https://img.shields.io/badge/Status-Submitted-2EA44F?style=for-the-badge)

Agentix is a modular, Harbor-compatible AI agent harness designed to execute autonomous tasks across structured data, documents, spreadsheets, web applications, and desktop environments.

Developed for **VNPT AI Hackathon 2026 — Track 2: The Builder**, Agentix focuses on reliable LLM orchestration, multimodal tool execution, context efficiency, output verification, and reproducible evaluation under constrained computational environments.

---

## Table of Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [System Architecture](#system-architecture)
- [Execution Workflow](#execution-workflow)
- [Technology Stack](#technology-stack)
- [Repository Structure](#repository-structure)
- [Getting Started](#getting-started)
- [Docker Deployment](#docker-deployment)
- [Testing and Evaluation](#testing-and-evaluation)
- [Benchmark Results](#benchmark-results)
- [Security and Compliance](#security-and-compliance)
- [Limitations](#limitations)
- [Roadmap](#roadmap)
- [Competition](#competition)
- [Author](#author)
- [License](#license)

---

## Overview

Large language models provide reasoning capabilities, but reliable autonomous execution requires additional engineering infrastructure.

Agentix addresses this challenge by providing a structured execution layer around LLMs, coordinating model requests, task observations, tool interactions, context management, verification, and execution logging.

Rather than relying solely on model-generated responses, Agentix enables an agent to interact with isolated task environments, perform practical operations, and validate generated outputs before completing a task.

### Core Objectives

- Reliable autonomous task execution.
- Efficient management of LLM requests and context.
- Multimodal interactions across heterogeneous environments.
- Automated output and input-integrity verification.
- Reproducible execution through structured trajectories.
- Compatibility with resource-constrained container environments.

## Key Features

| Capability | Description |
|---|---|
| Autonomous Agent Loop | Iterative observation, reasoning, tool execution, and verification |
| LLM Orchestration | Model selection and gateway-based communication |
| Context Management | Historical context compaction and image reduction |
| Spreadsheet Processing | XLSX inspection, editing, creation, and numeric type preservation |
| Document Intelligence | PDF extraction, page rendering, and visual inspection |
| Web Interaction | Internal web operations and structured HTML table extraction |
| Desktop Automation | Screenshot-based interaction through Desktop API and X11 |
| Output Verification | File existence, format validity, and protected input checks |
| Execution Monitoring | Structured ATIF trajectories and token metrics |
| Resource Management | Request limits, bounded retries, deadlines, and concurrency limits |
| Containerization | Docker packaging for isolated execution |

---

## System Architecture

```mermaid
flowchart TD
    A[Task Instruction] --> B[Harbor BaseAgent]

    subgraph AGENT[Agentix Runtime]
        B --> C[MinhAgent Orchestrator]
        C --> D[Context Management]
        D --> E[Model Gateway Client]
        E --> F[LLM Response & Tool Calls]

        F --> G[Tool Dispatcher]

        G --> H1[File & Spreadsheet Tools]
        G --> H2[PDF & Image Tools]
        G --> H3[Web Tools]
        G --> H4[Desktop & X11 Tools]

        H1 --> I[Isolated Task Environment]
        H2 --> I
        H3 --> I
        H4 --> I

        I --> J[Environment Observation]
        J --> C

        C --> K[Output Verification]
        K -->|Corrections Required| C
        K -->|Verified or Terminated| L[Task Result]
    end

    E --> M[VNPT AI Models]
    C --> N[Trajectory Recorder]
    J --> N
    K --> N
    N --> O[ATIF trajectory.json]
```

### Architecture Components

| Component | Responsibility |
|---|---|
| Agent Orchestrator | Manages agent lifecycle, task execution, termination, and step budgets |
| Model Gateway | Communicates with supported LLMs and manages model requests |
| Context Management | Reduces redundant observations and historical context |
| Tool Dispatcher | Executes environment operations through appropriate adapters |
| GUI State Manager | Tracks observation-based progress and document completeness |
| Output Verifier | Validates generated artifacts and protected input integrity |
| Trajectory Recorder | Records agent interactions in Harbor ATIF format |
| Vision Audit | Captures bounded, content-addressed visual evidence |

---

## Execution Workflow

Agentix uses an iterative execution loop rather than a single LLM request.

```mermaid
flowchart LR
    A[Instruction] --> B[Observe]
    B --> C[Reason]
    C --> D[Select Tool]
    D --> E[Execute]
    E --> F[Inspect Result]
    F --> G{Task Complete?}
    G -->|No| B
    G -->|Yes| H[Verify Output]
    H --> I{Verification Passed?}
    I -->|No| B
    I -->|Yes| J[Finish]
```

1. **Instruction:** Receive task requirements from Harbor.
2. **Observation:** Inspect relevant files, documents, or environment state.
3. **Reasoning:** Request a model response using the current context.
4. **Tool Selection:** Determine the appropriate environment operation.
5. **Execution:** Perform the selected action through an authorized adapter.
6. **Feedback:** Collect and interpret execution results.
7. **Verification:** Validate output artifacts and check relevant input integrity.
8. **Completion:** Finalize the result and persist execution metrics.

Execution also terminates when applicable step, deadline, or resource limits are reached.

### Model Orchestration

Agentix integrates with VNPT AI's supported model gateway.

| Model | Supported |
|---|---|
| v-flash | Yes |
| v-swift | Yes |
| v-pro | Yes |

The model client supports:

- Model selection from configured endpoints.
- Process-shared rate limiting.
- Per-model token budgets.
- Request timeout management.
- Bounded retries.
- Context-length error handling.
- Token usage tracking.

The current development configuration uses conservative Round 1 defaults of 20 requests per minute and 200,000 tokens per minute.

Rate limit coordination is process-local and should not be assumed to coordinate separate operating-system processes.

---

## Technology Stack

| Layer | Technology | Purpose |
|---|---|---|
| Programming | Python 3.12 | Core agent runtime |
| Agent Framework | Harbor 0.27.0 | Agent lifecycle and evaluation integration |
| LLM Integration | VNPT AI Gateway | Multi-model inference |
| API Communication | HTTPX | Asynchronous HTTP communication |
| Spreadsheet Processing | OpenPyXL | Excel manipulation and verification |
| Document Processing | PyPDF | PDF text extraction |
| PDF Rendering | PyPDFium2 | Document page rendering |
| Image Processing | Pillow | Image inspection and visual processing |
| GUI Automation | X11, Desktop API | Screenshot-based task execution |
| Containerization | Docker | Reproducible execution environment |
| Testing | Pytest | Unit and simulated integration testing |
| Observability | ATIF v1.8 | Structured agent trajectories |
| Version Control | Git & GitHub | Source control |

### Pinned Runtime Dependencies

The runtime dependency versions are defined in:

[`submission/requirements.txt`](submission/requirements.txt)

---

## Repository Structure

```text
Agentix/
├── submission/
│   ├── minh_harness/
│   │   ├── __init__.py
│   │   ├── agent.py
│   │   ├── models.py
│   │   ├── gui_state.py
│   │   ├── trajectory.py
│   │   ├── verify.py
│   │   ├── vision_audit.py
│   │   └── tools/
│   │       ├── env_tools.py
│   │       ├── gui_x11.py
│   │       └── gui_desktop.py
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── submission.json
│   └── README.md
├── work/
│   ├── tests/
│   │   └── test_minh_harness.py
│   └── reports/
│       └── examples_progress.md
├── .gitignore
└── README.md
```

### Main Modules

| Module | Description |
|---|---|
| `agent.py` | Core Harbor-compatible agent implementation |
| `models.py` | Model client, rate limits, and retry handling |
| `gui_state.py` | Observation-based GUI progress management |
| `env_tools.py` | Environment, file, web, and document tools |
| `gui_x11.py` | X11 desktop interaction |
| `gui_desktop.py` | Virtual desktop interaction |
| `verify.py` | Output and input-integrity verification |
| `trajectory.py` | ATIF trajectory generation and secret redaction |
| `vision_audit.py` | Bounded visual evidence logging |

---

## Getting Started

### Prerequisites

- Python 3.12
- Git
- Docker Engine
- Official VNPT AI Track 2 Starter Kit
- Authorized VNPT AI gateway credentials

The starter kit and gateway credentials are not distributed with this repository.

### 1. Clone the Repository

```bash
git clone https://github.com/dmins06/Agentix.git
cd Agentix
```

### 2. Create a Virtual Environment

```bash
python3.12 -m venv work/.venv
source work/.venv/bin/activate
```

### 3. Install Dependencies

```bash
python -m pip install --upgrade pip
python -m pip install -r submission/requirements.txt
python -m pip install pytest pytest-asyncio
```

### 4. Configure the Runtime

From the repository root:

```bash
export AGENTIX_ROOT="$PWD"
export PYTHONPATH="$AGENTIX_ROOT/submission"
export PYTHONDONTWRITEBYTECODE=1
export LITELLM_LOCAL_MODEL_COST_MAP=True
```

### 5. Prepare the Official Starter Kit

Obtain the official Track 2 Starter Kit through authorized competition channels.

Prepare a local working copy at:

```text
work/kit/
```

Install the `track2` CLI using the instructions distributed with the official kit.

Create the required environment configuration:

```dotenv
VNPTAI_API_KEY=your_authorized_api_key
VNPTAI_BASE_URL=your_authorized_gateway_url
VNPTAI_MODELS=your_authorized_model_list
```

Use the actual values specified by the competition organizers.

Never commit real credentials or environment files.

### 6. Verify the Environment

```bash
cd "$AGENTIX_ROOT/work/kit"
track2 doctor
```

### 7. Run an Example Task

First, verify the example task and grading environment:

```bash
track2 run \
  -p tasks/examples/d2.tra-nhieu-ma.s0004 \
  -a oracle \
  -n 1
```

Then execute the Agentix harness:

```bash
track2 run \
  -p tasks/examples/d2.tra-nhieu-ma.s0004 \
  --agent-import-path minh_harness.agent:MinhAgent \
  -n 1
```

The oracle is used only to validate the provided example evaluation environment, not as part of the submitted agent's inference process.

### Agent Entry Point

The Harbor agent entry point is defined in `submission/submission.json`:

```json
{
  "agent_import_path": "minh_harness.agent:MinhAgent"
}
```

`MinhAgent` implements Harbor's `BaseAgent` interface.

---

## Docker Deployment

Agentix is packaged using a Docker container targeting the competition execution environment.

### Build the Image

From the repository root:

```bash
docker build \
  --platform linux/amd64 \
  -t agentix-harness:local \
  submission
```

### Verify Container Compatibility

```bash
docker run --rm \
  --network none \
  --read-only \
  --user 65534:65534 \
  --tmpfs /tmp:size=1g \
  --tmpfs /work:size=1g \
  --memory 4g \
  --cpus 2 \
  --cap-drop ALL \
  --security-opt no-new-privileges \
  -e HOME=/work \
  -e LITELLM_LOCAL_MODEL_COST_MAP=True \
  --entrypoint python \
  agentix-harness:local \
  -c "from minh_harness.agent import MinhAgent; from harbor.agents.base import BaseAgent; assert issubclass(MinhAgent, BaseAgent); print('Agentix import check passed')"
```

This command verifies agent import compatibility under restricted container settings. It does not execute a live LLM task.

### Target Execution Environment

| Requirement | Target |
|---|---|
| Platform | Linux/AMD64 |
| Python | 3.12 |
| Harbor | 0.27.0 |
| CPU | 2 vCPU |
| RAM | 4 GB |
| Runtime User | Non-root |
| Root Filesystem | Read-only |
| Runtime Installation | Not required |

---

## Testing and Evaluation

Agentix includes unit tests and simulated end-to-end tests covering important runtime behavior.

### Testing Scope

- Agent initialization.
- Model response processing.
- Rate limiter behavior.
- Tool execution.
- Spreadsheet processing.
- Output validation.
- Trajectory recording.
- Error handling and recovery.

### Run the Test Suite

From the repository root, with the virtual environment activated:

```bash
PYTHONPATH="$PWD/submission" \
LITELLM_LOCAL_MODEL_COST_MAP=True \
python -m pytest work/tests/test_minh_harness.py -v
```

**Development note:** Some existing tests reference the original development workspace and starter-kit fixtures through absolute paths. These paths must be adapted to the local installation before running the complete suite on another machine.

---

## Benchmark Results

### Example Task Evaluation

The development benchmark recorded full reward on six official starter-kit example tasks.

| Task Family | Reward |
|---|---:|
| D1 | 1.000 |
| D2 | 1.000 |
| D3 | 1.000 |
| D4 | 1.000 |
| D5 | 1.000 |
| D6 | 1.000 |
| **Total** | **6/6 examples** |

### Representative Public Tasks

| Task Capability | Validation Status |
|---|---|
| X11 Desktop Interaction | Internally verified |
| Virtual Desktop API | Internally verified |
| Spreadsheet and PDF Processing | Internally verified |
| Handwritten Document Processing | Internally verified |
| Web Application and PDF Processing | Internally verified |

All five representative public tasks were executed and internally checked against their instructions.

Public tasks did not provide an official verifier in this evaluation, so these results must not be interpreted as official reward scores.

### Evaluation Metrics

Agentix records and analyzes:

- Task reward, when an official verifier is available.
- Task completion status.
- Input and output token consumption.
- Execution time.
- Tool interactions.
- Exceptions and termination reasons.
- Output integrity.

Detailed development results are available in:

[Examples and Public Tasks Evaluation Report](work/reports/examples_progress.md)

### Benchmark Disclaimer

These results represent selected development experiments conducted on December 30, 2026. They do not establish overall performance across the full private test dataset and are not official competition rankings.

---

## Security and Compliance

Agentix is designed with isolation, restricted execution, and credential protection in mind.

### Security Mechanisms

- Environment-scoped tool execution.
- Non-root container compatibility.
- Read-only root filesystem compatibility.
- Credential redaction in trajectory logs.
- Protected input integrity checks.
- Bounded visual evidence retention.
- Controlled retries and execution deadlines.
- GUI-specific interaction modes.

### Competition Integrity

The repository excludes sensitive and restricted local artifacts, including:

- API keys and authentication tokens.
- `.env.team` configuration.
- Local execution jobs.
- Private competition datasets.
- Reference solutions.
- Generated submission archives.

Users must supply their own authorized starter kit and gateway credentials.

---

## Limitations

- Model quality and gateway availability influence execution reliability.
- Screenshot-based interaction can introduce latency and visual interpretation errors.
- Long-running tasks may exceed configured execution budgets.
- Rate limit coordination is limited to a single Python process.
- Internal validation does not guarantee semantic correctness across all task categories.
- Full test-suite portability requires improvements to local fixture path handling.
- Generalization beyond supported competition environments requires additional evaluation.

---

## Roadmap

### Phase 1 — Core Harness

- [x] Harbor-compatible agent lifecycle.
- [x] Model gateway integration.
- [x] Environment tool execution.
- [x] Structured trajectory recording.

### Phase 2 — Multimodal Execution

- [x] Spreadsheet processing.
- [x] PDF and image inspection.
- [x] Web interaction.
- [x] X11 and Desktop API support.

### Phase 3 — Reliability and Evaluation

- [x] Automated output verification.
- [x] Context history compaction.
- [x] Rate limiting and bounded retries.
- [x] Example benchmark execution.
- [x] Container packaging.

### Phase 4 — Future Improvements

- [ ] Expanded benchmark coverage.
- [ ] Improved model routing policies.
- [ ] More efficient context compression.
- [ ] Cross-process rate limit coordination.
- [ ] Portable testing infrastructure.
- [ ] Continuous regression evaluation.
- [ ] General-purpose harness configuration.

---

## Competition

| Information | Details |
|---|---|
| Event | VNPT AI Hackathon 2026 |
| Organizer | VNPT AI |
| Track | Track 2 — The Builder |
| Stage | Round 2 — Private Test |
| Project | Agentix |
| Category | AI Agent & Harness Engineering |
| Submission Status | Submitted |

Agentix was developed and submitted as an AI agent harness for the competition.

Development benchmarks are reported separately from official competition results.

---

## Author

**Le Hoang Duy Minh (Diminn)**

Data Science and Artificial Intelligence Student  
University of Transport Ho Chi Minh City (UTH), Vietnam

Primary interests:

- Data Engineering
- Artificial Intelligence
- AI Agent Engineering
- Harness Engineering

[![GitHub](https://img.shields.io/badge/GitHub-dmins06-181717?style=flat-square&logo=github)](https://github.com/dmins06)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-dmins06-0A66C2?style=flat-square&logo=linkedin)](https://www.linkedin.com/in/dmins06/)
[![Portfolio](https://img.shields.io/badge/Portfolio-Diminn-8B5CF6?style=flat-square)](https://my-portfolio-six-blond-38.vercel.app/)

---

## Acknowledgements

- VNPT AI — Competition organization and model gateway.
- Harbor — Agent evaluation and execution framework.
- Python Ecosystem — Runtime libraries and developer tooling.

---

## License

Agentix is licensed under the [MIT License](LICENSE).

Copyright © 2026 Le Hoang Duy Minh (Diminn).

Third-party dependencies and competition-provided materials remain subject to their respective licenses and applicable competition terms.
---

**Agentix — Engineering the infrastructure behind autonomous intelligence.**
