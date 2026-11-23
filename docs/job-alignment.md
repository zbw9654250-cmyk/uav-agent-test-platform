# 岗位对齐说明

## 目标方向

当前副本按保存的北京岗位摘要和公开 BOSS 搜索页做了工程定向，优先覆盖 Agent 应用、Agent 评测、RAG 和 AI 工具链。

公开页面样本反复出现的能力包括任务规划、工具调用、多轮上下文、记忆、RAG、LangChain 或 LangGraph、失败分析和服务化。项目只把已经落地的能力写进代码，未把岗位要求直接当成项目成果。

本次参考的公开样本包括 [Shopee AI 应用算法实习](https://www.zhipin.com/zhaopin/2bbf6820a35fc5103nJ83t0~/)、[杭州智能体算法](https://www.zhipin.com/zhaopin/3c57f33beaffef6503R42Nq6Eg~~/)、[北京 AI 应用开发](https://www.zhipin.com/zhaopin/c331d2bd271a8fdf1HB629i1GA~~/) 和 [美团搜索与 Agent](https://www.zhipin.com/zhaopin/3fb2139d699d438d1nB439y8FQ~~/)。页面内容会变动，链接只用于说明取样方向。

## 对照表

| 需求 | 代码位置 | 可核验内容 | 目前边界 |
| --- | --- | --- | --- |
| 工作流编排 | `agent/langgraph_workflow.py` | 可编译的五角色状态图和修复路由 | 默认节点是 smoke 节点，生产接入需注入真实角色函数 |
| 工具调用 | `mcp_layer/registry.py`、`mcp_layer/client.py` | 白名单、参数校验、本地或远程调用 | 不声称高并发压测 |
| MCP 服务化 | `mcp_layer/streamable_http_server.py` | Streamable HTTP 入口，保留 stdio | 需要部署方提供反向代理和鉴权 |
| 角色交接 | `agent/handoff_protocol.py` | `handoff.v1`、合法边、公开摘要和引用 | 引用对象仍由上层仿真适配器提供 |
| Agentic RAG | `rag/gateway/agentic.py`、`rag/gateway/retriever.py` | 混合召回、证据评分、查询改写、有限重试和 ACL | dense 分支依赖 BGE-M3 模型与 Qdrant，缺失时明确返回 BM25 fallback |
| Harness | `harness/` | 任务契约、工具预算、私有字段检查、轨迹回放 | 评测是离线规则检查，不替代线上业务成功率 |
| 观测 | `agent/observability.py` | 脱敏 JSONL 事件和延迟字段 | 未接入外部指标平台 |
| Coding Agent | 扩展点为 MCP 工具和 Executor | 可以挂接代码仓库检索、测试和修复工具 | 当前项目没有真实仓库编辑沙箱 |
| 多模态 | 扩展点为证据适配器 | 可在公开证据链中增加图像或视频引用 | 当前项目没有 VLM 训练或图文数据管线 |

## 运行验证

```bash
python -m unittest discover -s tests -v
python scripts/run_langgraph_smoke.py
```

这些检查验证的是工作流、交接和工具边界。它们不是岗位录用结果，也不是真实飞行安全结论。
