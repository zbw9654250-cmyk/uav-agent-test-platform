# UAV Agent Test Platform

An auditable multi-agent platform for fixed-wing ground control-surface tests. A natural-language test request is processed by separate roles for planning, execution, diagnosis, verification, and bounded recovery. Structured references connect the roles.

[Open the online demo](https://zbw9654250-cmyk.github.io/uav-agent-test-platform/index.en.html) · [中文说明](README.md)

## Research questions and results

- **Tool use.** The [25,789 ShareGPT examples](sft/README.md) cover request parsing, scenario generation, metrics, anomaly detection, diagnosis and tool calls. Grouping by task yielded 15,040 training, 5,311 validation and 5,438 test examples.
- **Model adaptation.** The study compared QLoRA adapters across six base models. On a separate 116-task online simulation validation set, GLM-4-32B improved from 68.97% to 94.83% strict success and from 93.32% to 98.95% mean role score. These runs informed checkpoint selection.
- **Longer tasks.** Window summaries and structured handoffs carry fault candidates, time ranges, supporting observations, counterevidence and constraints. A later Mixed120 configuration achieved 70/120 strict successes, 61.17% diagnosis macro F1, 77.81% event micro F1 and 74.17% multi-fault recall.

See the [evaluation protocols](docs/benchmark.md) for the distinction between these research summaries and the frozen results shipped with the public benchmark. Full scoring requires separate evaluator records.

## From a request to a report

```text
Natural-language request
    ↓
Retrieve procedures → Planner validates a registered test plan
    ↓ plan_ref
Executor runs the approved ground test
    ↓ job_ref
Retrieve field definitions → Diagnoser inspects public observations and proposes faults
    ↓ observation_ref / diagnosis_ref
Retrieve verification rules → Verifier reviews the result
    ↓
Structured decision and analysis report
```

The online demo replays a fixed public mock trace. It shows the request, RAG evidence, tool calls, role handoffs, public observations, diagnosis, and verifier report. It does not start a real flight-control loop or read hidden truth.

## Project capabilities

### Multi-agent workflow

The [LangGraph state graph](agent/langgraph_workflow.py) describes role transitions. The public runner also provides a Python orchestration path. Planner, Executor, Diagnoser and Verifier work in stages. Repairer handles recoverable errors. Handoffs carry `plan_ref`, `job_ref`, `observation_ref`, `diagnosis_ref`, and public summaries. The [handoff protocol](agent/handoff_protocol.py) checks role transitions, required fields and the schema version. It filters sensitive keys from public summaries.

### Agentic RAG

The lexical path supports term retrieval. With a vector index, the system can combine BGE-M3 dense retrieval with BM25. LangGraph adds query routing, role-specific query rewriting, evidence scoring, and bounded retries. Sources are public test procedures, observation fields, metric definitions, tool contracts, and recovery rules.

### MCP tool boundaries

The [role runner](agent/multi_agent.py) filters the tools available to each role and checks names before dispatch. The [local registry](mcp_layer/registry.py) routes requests to handlers that validate arguments and task state. The [MCP server](mcp_layer/server.py) exposes a subset of these tools. Call that subset locally or over [Streamable HTTP](docs/streamable-http.md).

### Harness engineering

The [harness contract](docs/harness-engineering.md) defines role permissions, retry limits and a tool budget. The Python runner limits tools and turns per role, and Repairer bounds retries. The global tool budget applies when a caller uses `HarnessState.record_tool_call`. The runner does not call it on every dispatch. JSON replay checks the run ID, presence of the four main roles, handoff records and sensitive field names.

### Controlled simulation and evaluation

The default scenario is a disarmed MANUAL elevator ground test for a Rascal fixed-wing aircraft. The system calculates tracking RMSE, MAE, maximum absolute error, and measured span. Mixed120 contains 12 normal cases, 48 single-fault cases and 60 multi-fault cases. The public package contains task inputs and observations without evaluator truth.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python examples/mock_demo.py
python scripts/run_langgraph_smoke.py
```

`mock_demo.py` does not start a simulator or call an external model. It loads a fixture and validates a public plan. Separate tests cover tool boundaries and observation formats.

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
