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

底层 `HybridRetriever` 没有被替换。它仍然执行 BGE-M3 向量召回和 BM25 召回，并按 `dense_weight` 和 `sparse_weight` 融合分数。[混合检索器](../rag/gateway/retriever.py) 对两路分数分别截去负值，再各自除以该路最大正分。默认融合权重为向量 0.65、BM25 0.35。若向量路未返回可用候选，直接使用归一化的 BM25 分数。此时如有命中，单轮接口返回 `bm25_fallback`，Agentic 接口返回 `agentic_hybrid_bm25_fallback`。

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

请求字段与 `/v1/retrieve` 兼容。直接调用 Agentic 网关时，`max_attempts` 表示允许改写的次数，限制在 0 至 3 次。默认值 2 对应首次检索加两次改写，响应的 `agentic.max_attempts` 因此是 3。[Agent 客户端](../agent/rag_client.py) 默认先请求 Agentic 接口，收到 HTTP 404 时尝试单轮接口。设置 `UAV_RAG_MODE=legacy` 可直接请求单轮接口。

## 公开响应

响应会保留 `items`、`retrieval_mode`、`embedding_status` 和 `warnings`，并增加：

- `agentic.query_history`
- `agentic.grade`
- `agentic.attempts`
- `agentic.trace`

trace 只记录节点、状态、查询历史和证据数量，不记录模型密钥、私有 truth 或原始进程输出。

## 当前边界

[证据评分](../rag/gateway/agentic.py) 使用确定性规则。有候选且查询词覆盖率或最高分达到 0.20 即通过。默认按各路最大值归一化，因此只要任一路有正分，其最佳候选的融合分至少为 0.35。此时即使覆盖率低，也容易首轮通过。判断改写是否真的发生，应检查 `agentic.query_history` 和 `agentic.trace`。命中分数不能单独证明证据足以回答问题。
