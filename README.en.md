# UAV Agent Test Platform

An auditable multi-agent platform for fixed-wing ground control-surface tests. A natural-language test request is processed by separate roles for planning, execution, diagnosis, verification, and bounded recovery. Structured references connect the roles.

[Open the online demo](https://zbw9654250-cmyk.github.io/uav-agent-test-platform/index.en.html) · [中文说明](README.md)

## From a request to a report

```text
Natural-language request
    ↓
Planner parses the request and validates a registered public test plan
    ↓ plan_ref
Agentic RAG routes the query and returns public procedures, field definitions, and metric rules
    ↓ evidence_refs
Executor runs the approved ground-test simulation
    ↓ job_ref
Diagnoser reads public observations and forms fault candidates
    ↓ observation_ref / diagnosis_ref
Verifier checks fields, units, references, and privacy boundaries
    ↓
Structured decision and analysis report
```

The online demo replays a fixed public mock trace. It shows the request, RAG evidence, tool calls, role handoffs, public observations, diagnosis, and verifier report. It does not start a real flight-control loop or read hidden truth.

## Project capabilities

### Multi-agent workflow

Planner, Executor, Diagnoser, Verifier, and Repairer keep separate contexts. Handoffs carry `plan_ref`, `job_ref`, `observation_ref`, `diagnosis_ref`, and public summaries. `agent/handoff_protocol.py` checks role edges, field allowlists, and handoff budgets.

### Agentic RAG

The RAG layer keeps BGE-M3 dense retrieval and BM25 hybrid retrieval. LangGraph adds query routing, role-specific query rewriting, evidence scoring, and bounded retries. Sources are public test procedures, observation fields, metric definitions, tool contracts, and recovery rules.

### MCP tool boundaries

The MCP registry assigns tools to roles and checks arguments, state, and public-data boundaries. Tools work through local calls or Streamable HTTP.

### Harness engineering

The harness defines task, role, tool, retry, and tool-budget contracts. The evaluator checks handoff legality, public-data boundaries, and retry budgets, and can replay JSON traces.

### Controlled simulation and evaluation

The default scenario is an unlocked MANUAL elevator ground test for a Rascal fixed-wing aircraft. The system calculates tracking RMSE, MAE, maximum absolute error, and measured span. Mixed120 contains 60 single-fault simulation tasks and 60 multi-fault simulation tasks. The public package contains task inputs and observations without evaluator truth.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python examples/mock_demo.py
python scripts/run_langgraph_smoke.py
```

`mock_demo.py` does not start a simulator or call an external model. It checks public-plan validation, MCP tool boundaries, and the public observation format.

Start the local MCP Streamable HTTP service:

```bash
python scripts/run_mcp_streamable_http.py --host 127.0.0.1 --port 8765 --path /mcp
```

Start the local RAG gateway:

```bash
python rag/gateway/app.py --port 8102
```

For an OpenAI-compatible model service, copy `.env.example`, set `UAV_LLM_BASE_URL`, `UAV_LLM_MODEL`, and the API key, then run `scripts/run_single_agent.py` or `scripts/run_multi_agent.py`. The default examples do not require a GPU, WSL, or a model service.

## Public data and models

- [UAV Agent SFT dataset](https://huggingface.co/datasets/zbbwww23/uav-agent-sft-public), with train, validation, and test splits.
- [Mixed120 benchmark](https://huggingface.co/datasets/zbbwww23/uav-agent-mixed120-benchmark), with 120 public simulation tasks.
- [UAV Agent Qwen3 32B adapter](https://huggingface.co/zbbwww23/uav-agent-qwen3-32b)
- [UAV Agent GLM4 32B adapter](https://huggingface.co/zbbwww23/uav-agent-glm4-32b)
- [UAV Agent Qwen2.5 72B adapter](https://huggingface.co/zbbwww23/uav-agent-qwen25-72b)
- [UAV Agent Phi4 mini adapter](https://huggingface.co/zbbwww23/uav-agent-phi4-mini)

SFT data and the online-style evaluation benchmark are published separately.

## Repository layout

```text
agent/                                  Agent roles, LangGraph graph, handoffs, and model runtime
harness/                                Task contracts, policy checks, trace evaluation, and replay
mcp_layer/                              MCP registry, local calls, and Streamable HTTP
rag/                                    Public retrieval and gateway
simulation/uav-simulation/workflows/    Frozen workflows, scenarios, and adapters
benchmark/mixed120/                     Mixed120 public inputs and manifest
sft/                                    SFT data manifest and synthetic candidate build
scripts/                                Launch and smoke-test entry points
examples/                               Redacted mock examples
tests/                                  Unit tests
docs/                                   Architecture, data, and release notes
```

## Release boundary

The repository contains the project orchestration, adapters, public scenarios, public Mixed120 inputs, and tests. Model weights, API keys, private candidate answers, evaluator truth, per-run logs, Qdrant data, WSL simulator runtimes, and binaries are excluded.

ArduPilot and JSBSim are external dependencies with their own licenses. See [`NOTICE.md`](NOTICE.md).

## License

Project-owned code is released under the MIT License. External dependencies, third-party data sources, model weights, and services follow their own licenses or terms.
