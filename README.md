# UAV Agent Test Platform

[English](README.en.md)

本项目研究**面向无人机飞控测试的多智能体仿真工作流**。以固定翼地面舵面测试为例，系统从自然语言请求生成计划，执行受控测试，读取时序观测，定位故障，再核对结论与引用。每一步都保留可供复查的记录。

[打开在线演示](https://zbw9654250-cmyk.github.io/uav-agent-test-platform/) · [查看 Hugging Face 数据集和模型](#公开数据与模型)

## 研究内容与结果

| 问题 | 方法与结果 |
| --- | --- |
| 怎样让模型按规程调用工具？ | 围绕需求解析、场景生成、指标计算、异常检测、故障诊断和工具调用，按任务分组整理 [25,789 条 ShareGPT 样本](sft/README.md)。训练、验证、测试分别为 15,040、5,311、5,438 条。 |
| 微调能改善哪些环节？ | 对六个底座做 QLoRA 对比。在另设的 116 条在线仿真验证任务上，GLM-4-32B 严格成功率从 68.97% 升至 94.83%，五角色平均分从 93.32% 升至 98.95%。该验证集用于选检查点。 |
| 怎样减少长任务中的信息丢失？ | 将窗口范围、候选故障、支持观测、反证与约束整理成交接记录。后续 Mixed120 研究中，组合配置严格成功 70/120，诊断 Macro-F1 为 61.17%，事件 Micro-F1 为 77.81%，多故障召回率为 74.17%。 |

[评测说明](docs/benchmark.md) 区分了在线仿真验证、仓库随附的冻结基准及后续窗口实验。上表为研究汇总，公开包提供输入和部分冻结统计。完整评测依赖独立保存的真值与运行记录。

## 一次请求如何完成

```text
自然语言请求
    ↓
检索测试规程 → Planner 校验登记计划
    ↓ plan_ref
Executor 执行已批准的地面仿真任务
    ↓ job_ref
检索字段与指标 → Diagnoser 读取公开观测，提出故障候选
    ↓ observation_ref / diagnosis_ref
检索核验依据 → Verifier 核对结果
    ↓
结构化判断与分析评价报告
```

在线演示使用一条固定的公开 mock 轨迹。页面会逐步展示输入、RAG 证据、工具调用、角色交接、公开观测、诊断结果和 Verifier 报告。演示不启动真实飞行控制，也不读取隐藏 truth。

## 项目能力

### 多智能体工作流

[LangGraph 状态图](agent/langgraph_workflow.py) 描述角色调度，公开多智能体运行入口也提供 Python 编排路径。Planner、Executor、Diagnoser、Verifier 分阶段工作，Repairer 在可恢复错误时介入。角色之间只传递 `plan_ref`、`job_ref`、`observation_ref`、`diagnosis_ref` 和公开摘要。[交接协议](agent/handoff_protocol.py) 检查角色之间能否交接、必填字段和协议版本，并过滤公开摘要中的敏感键。

### Agentic RAG

基础路径支持词项检索。配置向量索引后，可结合 BGE-M3 向量与 BM25 混合召回。LangGraph 在召回之上增加查询路由、角色化查询改写、证据评分和有限重试。检索内容来自公开测试规程、观测字段、指标定义、工具契约和恢复规则。

### MCP 工具边界

[多角色入口](agent/multi_agent.py) 按角色筛选工具，派发前再次检查工具名。[本地注册表](mcp_layer/registry.py) 把请求交给对应的工具函数，由函数检查参数和运行状态。[MCP Server](mcp_layer/server.py) 通过装饰器公开其中一部分工具。这些工具既可在进程内调用，也可通过 [Streamable HTTP](docs/streamable-http.md) 调用。

### Harness Engineering

[运行契约](docs/harness-engineering.md) 定义角色权限、修复次数和工具调用预算。公开 Python 入口按角色限制可用工具和对话轮数，Repairer 限制恢复次数。运行时可调用 `HarnessState.record_tool_call` 执行全局工具计数，当前入口未逐次接入这个计数器。回放 JSON 时，Evaluator 检查运行编号、四个主角色是否齐全、交接记录和敏感字段名。

### 受控仿真与评测

默认场景是 Rascal 固定翼的未解锁 MANUAL 地面升降舵测试。系统计算 tracking RMSE、MAE、最大绝对误差和测量跨度。Mixed120 提供 12 个正常、48 个单故障和 60 个多故障仿真任务，公开包只包含任务输入和观测，不包含评测真值。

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

`mock_demo.py` 不启动仿真，也不请求外部模型。它读取固定样例并校验公开计划。工具边界和观测格式另有单元测试。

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
