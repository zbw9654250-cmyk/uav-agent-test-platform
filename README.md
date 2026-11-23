# UAV Agent Test Platform

面向固定翼地面舵面测试的可审计多智能体平台示例。

它把一条测试请求交给多个角色处理。Planner 校验测试计划，Executor 运行已批准的任务，Diagnoser 读取公开观测，Verifier 检查证据，Repairer 在失败时有限重试。角色之间通过结构化引用交接，模型不会直接共享另一角色的完整上下文。

项目的输入是一条自然语言测试请求和仓库登记的公开场景。输出是一条可以回放的证据链。

```text
request
  -> Planner -> plan_ref
  -> Executor -> job_ref
  -> Diagnoser -> observation_ref / diagnosis_ref
  -> Verifier -> evidence report
  -> Repairer -> bounded recovery when needed
```

## 岗位定向

这个副本按当前保存的 BOSS 直聘岗位样本整理，目标方向是 Agent 应用开发、Agent 评测与可靠性、RAG 和 AI 工具链工程。

| 岗位常见要求 | 项目中的实现 |
| --- | --- |
| LangChain 或 LangGraph 工作流 | `agent/langgraph_workflow.py` 提供 Planner、Executor、Diagnoser、Verifier、Repairer 状态图 |
| 任务规划和工具调用 | MCP 工具白名单、角色权限和参数校验 |
| 多智能体交接 | `agent/handoff_protocol.py` 生成 `handoff.v1` 信封，交接只携带引用和公开摘要 |
| Agentic RAG | 在混合召回之上增加路由、证据评分、角色化改写和有限重试 |
| Agent 评测 | `harness/evaluator.py` 检查角色进度、交接合法性和公开数据边界 |
| 工程化部署 | MCP 同时支持本地调用和 Streamable HTTP，见 `docs/streamable-http.md` |
| 可观测性 | `agent/observability.py` 写入脱敏 JSONL 事件，支持轨迹回放 |

岗位样本来自公开搜索页和本地保存的岗位摘要。岗位内容会变化，项目没有把搜索页词频当成岗位覆盖率。当前项目更适合 Agent 应用、工作流和评测平台岗位。它没有把当前 UAV 项目包装成 VLM 训练、真实飞行闭环或高并发线上系统。

## Harness Engineering

Harness 是模型之外的任务控制层。它把任务、允许的角色、允许的工具、修复次数和工具预算写成契约，再在运行后检查轨迹。

- `harness/contracts.py` 定义任务和运行状态。
- `harness/policy.py` 在模型调用之外检查工具权限和私有字段。
- `harness/evaluator.py` 对公开轨迹做离线评测。
- `harness/replay.py` 重新读取 JSON 轨迹，复现同一组检查。
- `agent/handoff_protocol.py` 拒绝非法角色边和私有字段，避免错误在角色间扩散。

这层让系统可以回答“哪个角色交接失败、调用了什么工具、是否超过修复预算”，而不是只保存模型最后一句话。

## 快速开始

```bash
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows PowerShell
# .venv\\Scripts\\Activate.ps1
python -m pip install -r requirements.txt

python -m unittest discover -s tests -v
python examples/mock_demo.py
python scripts/run_langgraph_smoke.py
```

`mock_demo.py` 不启动仿真，也不请求外部模型。它只验证公开计划、MCP 工具边界和公开观测格式。LangGraph smoke 运行一条无外部依赖的状态图，用于检查节点和路由。

## 启动 MCP 服务

默认保留本地注册表调用。需要让独立 Agent 进程通过 Streamable HTTP 调用工具时，启动：

```bash
python scripts/run_mcp_streamable_http.py --host 127.0.0.1 --port 8765 --path /mcp
```

服务地址是 `http://127.0.0.1:8765/mcp`。客户端示例：

```python
from mcp_layer.streamable_http_client import call_remote_tool_sync

result = call_remote_tool_sync(
    "retrieve_public_knowledge",
    {"query": "tracking_rmse_rad", "role": "diagnoser", "top_k": 4},
    base_url="http://127.0.0.1:8765/mcp",
)
```

已有的本地 Agent 代码可以通过环境变量选择远程工具：

```powershell
$env:MCP_TRANSPORT = "streamable-http"
$env:MCP_STREAMABLE_HTTP_URL = "http://127.0.0.1:8765/mcp"
```

stdio 入口仍然保留，适合本地调试。`--stateless` 可用于无状态 HTTP worker。

## RAG 和测试场景

RAG 底层保留 BGE-M3 dense + BM25 的混合召回。BGE-M3 模型和 Qdrant 可用时执行加权融合，依赖不可用时才返回明确的 BM25 fallback。上层 Agentic RAG 通过 LangGraph 做查询路由、证据评分、角色化查询改写和有限重试，接口是 `/v1/agentic-retrieve`。资料只来自仓库中的公开测试规程、观测字段、指标定义和工具契约，不能扩大角色的工具权限。

当前仿真对象是 Rascal 固定翼的未解锁 MANUAL 地面升降舵测试。测试计算 RMSE、MAE、最大绝对误差和测量跨度。物理故障真值只用于评估侧，Agent 只读取 `public/` 观测。

启动本地 RAG 网关：

```bash
python rag/gateway/app.py --port 8102
```

接入 OpenAI 兼容模型时，复制 `.env.example` 并设置 `UAV_LLM_BASE_URL`、`UAV_LLM_MODEL` 和 API key，再运行：

```bash
python scripts/run_single_agent.py
python scripts/run_multi_agent.py
```

真实 SITL 是可选集成。默认示例不需要 GPU、WSL 或模型服务。

## Mixed120 benchmark

项目使用最新的 Mixed120 合成评测集验证单故障和多故障诊断。数据集包含 120 个案例，其中 60 个单故障案例和 60 个多故障案例。两种输入条件分别使用 64 个公开原始观测和结构化工具输入，因此完整消融实验包含 240 个 case-condition evaluation cells。

公开输入、文件校验和评测摘要位于 `benchmark/mixed120/`。评测集不是训练集，故障真值和逐例模型输出不进入仓库。

```bash
python scripts/verify_mixed120.py benchmark/mixed120
```

完整数据说明和重建命令见 [`benchmark/mixed120/README.md`](benchmark/mixed120/README.md)。指标和评测边界见 [`docs/benchmark.md`](docs/benchmark.md)。当前冻结结果包含 960 条记录，所有记录通过 schema、公开报告和引用检查。单故障分支最高准确率为 0.65，多故障事件 F1 目前为 0，因此项目没有把多故障诊断写成已解决能力。

## SFT 数据集

微调数据和评测数据分开管理。当前六个模型绑定的是混合来源的 `agent_dataset_isolated_v1`，离线 SFT 使用 train 15,040 条，validation 5,311 条，test 5,438 条。online_validation 116 条和 online_test 114 条只用于在线选择与最终测试，不进入 SFT。`G3_simulation_sft_v2` 是 7,824 条待审核的候选合成构建，当前没有人工批准，也没有训练资格。

数据统计、来源构成、隔离检查和重建命令见 [`sft/README.md`](sft/README.md)。仓库只发布 metadata 和脱敏 schema 示例，不发布完整历史消息、私有答案或第三方原始数据。

## 目录

```text
agent/                                  角色、LangGraph 图、交接和模型接入
harness/                                任务契约、策略检查、轨迹评测和回放
mcp_layer/                              MCP 工具注册、本地调用和 Streamable HTTP
rag/                                    公开知识检索和网关
simulation/uav-simulation/workflows/    冻结流程、场景和适配器
benchmark/mixed120/                     Mixed120 公开输入、manifest 和聚合摘要
sft/                                    微调数据清单、候选合成构建和格式示例
scripts/                                启动入口和 smoke 检查
examples/                               脱敏 mock 示例
tests/                                  单元测试
docs/                                   岗位对齐、MCP 和 Harness 说明
```

## 发布边界

仓库只包含自有编排、适配、公开场景、Mixed120 的公开输入、SFT metadata 和测试代码。模型权重、API key、完整训练集、候选包私有答案、评测真值、逐例运行日志、Qdrant 数据、WSL 仿真运行时和二进制文件不在仓库中。真实运行产生的日志和 truth 只保存在本地，不应提交到 GitHub。

ArduPilot 和 JSBSim 属于外部依赖，遵循各自上游许可证。发布前请阅读 `NOTICE.md`。

## 当前边界

- 研究对象是地面舵面测试流程，不是空中闭环飞行控制。
- 默认场景是公开的受控仿真协议，不代表真实飞机诊断精度。
- smoke 结果用于验证数据流、交接和隐私边界，不作为跨平台性能承诺。

## License

仓库自有代码按 MIT License 发布。ArduPilot、JSBSim、第三方数据源、模型权重和外部服务遵循各自许可证或使用条款，详见 [`NOTICE.md`](NOTICE.md)。
