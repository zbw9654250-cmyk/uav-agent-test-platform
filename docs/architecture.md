# 架构说明

## 运行入口

[多角色运行入口](../scripts/run_multi_agent.py) 使用 Python 串联各阶段。[LangGraph 状态图](../agent/langgraph_workflow.py) 支持注入角色节点。[运行契约](harness-engineering.md) 定义工具权限、预算和交接检查。查看轨迹时，分别核对实际工具调用、交接记录与最终任务结果。

## 数据流

1. 检索公开规程后，Planner 接收受控测试请求，把它和仓库内的公开场景做精确匹配。
2. Executor 只接收 `plan_ref`，调用登记的地面测试入口并返回 `job_ref`。
3. Diagnoser 根据字段与指标说明，使用 `job_ref`，读取 `public/` 观测和指标，不能访问隐藏 truth。
4. Verifier 结合核验规则检查结果。结构校验与事件定位分开计分，单位与引用的正确性需要额外核对。
5. Repairer 只处理工作流错误，动作集合是 `retry_tool`、`requery_rag`、`replan` 和 `stop_and_report`，并受最大重试次数限制。

每个角色维护独立消息历史。跨角色传递的是引用和公开摘要，而不是整段对话。MCP registry 是第二层权限边界，模型提出的工具调用仍要经过参数和状态检查。

## RAG

RAG 文档包含公开工具契约、场景边界、观测字段、指标定义和恢复规则。默认可用 BM25/词项检索。需要语义检索时可接入 Qdrant 与 BGE-M3，但向量索引和模型权重由使用者本地构建，不能提交到仓库。

## 仿真边界

仓库里的冻结流程描述 ArduPilot Plane SITL + JSBSim 的可选集成接口。默认 mock 示例不会启动仿真。真实运行必须由用户提供外部运行时，按适配器要求把任务输出写到本地 `runs/simulation/` 目录，运行产物不随源码发布。

## 评测边界

公开的 Mixed120 评测集位于 `benchmark/mixed120/`。公开包只包含 120 个案例的任务和观测文件。评测真值只在评估侧使用，Agent 运行时不能访问。冻结实验包含 8 个分支和 960 条记录。后续窗口实验独立汇总，详见[评测说明](benchmark.md)。
