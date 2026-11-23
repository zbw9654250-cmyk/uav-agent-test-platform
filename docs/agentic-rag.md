# Agentic RAG

## 选择

项目保留原有的 BGE-M3 dense + BM25 混合检索，并在上面增加 Agentic RAG 控制层。当前资料规模和权限模型适合做受控的检索循环。直接引入 Graph RAG 会增加实体抽取、关系维护和图数据库运维，暂时不能给当前 UAV 测试知识带来同等收益。

## 与原始流程的区别

```text
原始混合 RAG
query -> dense + BM25 -> score fusion -> top-k evidence

当前 Agentic RAG
query -> route -> hybrid retrieve -> grade evidence
                         ↑             |
                         └ rewrite <---┘
                              |
                         bounded retry
```

底层 `HybridRetriever` 没有被替换。它仍然执行 BGE-M3 向量召回和 BM25 召回，并按 `dense_weight` 和 `sparse_weight` 融合分数。模型或 Qdrant 不可用时，响应会标记 `bm25_fallback`，不会伪装成 dense 检索。

## Agentic 节点

- `route_query` 根据角色和查询决定是否进入检索。
- `hybrid_retrieve` 调用原有混合检索器。
- `grade_evidence` 检查命中条数、查询词覆盖和最高分。
- `rewrite_query` 根据 Planner、Diagnoser、Verifier 或 Repairer 的职责补充领域词。
- `finalize` 返回证据、评分、查询历史和可回放 trace。

网关接口是：

```text
POST /v1/agentic-retrieve
```

请求字段与 `/v1/retrieve` 兼容，并支持 `max_attempts`。Agent 客户端默认使用 Agentic RAG。设置 `UAV_RAG_MODE=legacy` 可以回到原始单轮混合检索接口。

## 公开响应

响应会保留 `items`、`retrieval_mode`、`embedding_status` 和 `warnings`，并增加：

- `agentic.query_history`
- `agentic.grade`
- `agentic.attempts`
- `agentic.trace`

trace 只记录节点、状态、查询历史和证据数量，不记录模型密钥、私有 truth 或原始进程输出。

## 当前边界

当前证据评分是确定性的规则评分，不是 LLM-as-a-Judge。它已经具备 Agentic RAG 的路由、反思、改写和重试结构。后续如果有稳定的本地模型服务，可以只替换 `grade_evidence` 和 `rewrite_query`，不需要改动底层混合检索或 MCP 工具边界。
