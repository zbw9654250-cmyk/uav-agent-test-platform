# UAV Agent Test Platform

[English](README.en.md)

一个面向固定翼地面舵面测试的可审计多智能体平台。系统把自然语言测试请求交给多个角色处理，并用结构化引用连接规划、执行、诊断、核验和恢复。

[打开在线演示](https://zbw9654250-cmyk.github.io/uav-agent-test-platform/) · [查看 Hugging Face 数据集和模型](#公开数据与模型)

## 一次请求如何完成

```text
自然语言请求
    ↓
Planner 解析请求并校验公开测试计划
    ↓ plan_ref
Agentic RAG 路由查询并返回带来源的测试规程、字段定义和指标规则
    ↓ evidence_refs
Executor 执行已批准的地面仿真任务
    ↓ job_ref
Diagnoser 读取公开观测并形成故障候选
    ↓ observation_ref / diagnosis_ref
Verifier 检查字段、单位、引用和隐私边界
    ↓
结构化判断与分析评价报告
```

在线演示使用一条固定的公开 mock 轨迹。页面会逐步展示输入、RAG 证据、工具调用、角色交接、公开观测、诊断结果和 Verifier 报告。演示不启动真实飞行控制，也不读取隐藏 truth。

## 项目能力

### 多智能体工作流

Planner、Executor、Diagnoser、Verifier 和 Repairer 维护独立上下文。角色之间只传递 `plan_ref`、`job_ref`、`observation_ref`、`diagnosis_ref` 和公开摘要。`agent/handoff_protocol.py` 对角色边、字段白名单和交接预算做检查。

### Agentic RAG

RAG 保留 BGE-M3 dense 和 BM25 的混合召回。LangGraph 在召回之上增加查询路由、角色化查询改写、证据评分和有限重试。检索内容来自公开测试规程、观测字段、指标定义、工具契约和恢复规则。

### MCP 工具边界

MCP registry 为每个角色登记可用工具，并检查参数、状态和公开数据边界。工具既支持本地调用，也支持 Streamable HTTP。

### Harness Engineering

Harness 将任务、角色、工具、重试次数和工具预算写成运行契约。运行结束后，Evaluator 检查交接是否合法、是否越过公开数据边界、是否超过修复预算，并支持从 JSON 轨迹回放。

### 受控仿真与评测

默认场景是 Rascal 固定翼的未解锁 MANUAL 地面升降舵测试。系统计算 tracking RMSE、MAE、最大绝对误差和测量跨度。Mixed120 提供 60 个单故障仿真任务和 60 个多故障仿真任务，公开包只包含任务输入和观测，不包含评测真值。

## 快速开始

```bash
python -m venv .venv

# Linux/macOS
source .venv/bin/activate

# Windows PowerShell
# .venv\Scripts\Activate.ps1

python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python examples/mock_demo.py
python scripts/run_langgraph_smoke.py
```

`mock_demo.py` 不启动仿真，也不请求外部模型。它只验证公开计划、MCP 工具边界和公开观测格式。

启动本地 MCP Streamable HTTP 服务：

```bash
python scripts/run_mcp_streamable_http.py --host 127.0.0.1 --port 8765 --path /mcp
```

启动本地 RAG 网关：

```bash
python rag/gateway/app.py --port 8102
```

接入 OpenAI 兼容模型时，复制 `.env.example`，设置 `UAV_LLM_BASE_URL`、`UAV_LLM_MODEL` 和 API key，再运行：

```bash
python scripts/run_single_agent.py
python scripts/run_multi_agent.py
```

默认示例不需要 GPU、WSL 或模型服务。真实 SITL 是可选集成，运行日志和 truth 只保存在本地。

## 公开数据与模型

- [UAV Agent SFT dataset](https://huggingface.co/datasets/zbbwww23/uav-agent-sft-public)，包含 train、validation 和 test 三个分割。
- [Mixed120 benchmark](https://huggingface.co/datasets/zbbwww23/uav-agent-mixed120-benchmark)，包含 120 个公开仿真任务。
- [UAV Agent Qwen3 32B adapter](https://huggingface.co/zbbwww23/uav-agent-qwen3-32b)
- [UAV Agent GLM4 32B adapter](https://huggingface.co/zbbwww23/uav-agent-glm4-32b)
- [UAV Agent Qwen2.5 72B adapter](https://huggingface.co/zbbwww23/uav-agent-qwen25-72b)
- [UAV Agent Phi4 mini adapter](https://huggingface.co/zbbwww23/uav-agent-phi4-mini)

SFT 数据和在线评测 benchmark 分开发布。SFT 数据卡包含数据来源、分割和字段说明。

## 目录

```text
agent/                                  Agent 角色、LangGraph 图、交接和模型接入
harness/                                任务契约、策略检查、轨迹评测和回放
mcp_layer/                              MCP 工具注册、本地调用和 Streamable HTTP
rag/                                    公开知识检索和网关
simulation/uav-simulation/workflows/    冻结流程、场景和适配器
benchmark/mixed120/                     Mixed120 公开输入和 manifest
sft/                                    微调数据清单和候选合成构建
scripts/                                启动入口和 smoke 检查
examples/                               脱敏 mock 示例
tests/                                  单元测试
docs/                                   架构、数据和发布说明
```

## 发布边界

仓库包含自有编排、适配、公开场景、Mixed120 公开输入和测试代码。模型权重、API key、候选包私有答案、评测真值、逐例运行日志、Qdrant 数据、WSL 仿真运行时和二进制文件不在仓库中。

ArduPilot 和 JSBSim 属于外部依赖，遵循各自上游许可证。详见 [`NOTICE.md`](NOTICE.md)。

## License

仓库自有代码按 MIT License 发布。外部依赖、第三方数据源、模型权重和服务遵循各自许可证或使用条款。
