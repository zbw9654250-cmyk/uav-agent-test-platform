# Streamable HTTP

## 服务端

MCP 服务使用官方 Python SDK 的 Streamable HTTP 传输。默认地址是 `http://127.0.0.1:8765/mcp`。

```bash
python scripts/run_mcp_streamable_http.py \
  --host 127.0.0.1 \
  --port 8765 \
  --path /mcp
```

需要无状态 worker 时增加 `--stateless`。生产部署仍应在网关层配置鉴权、限流和访问日志，仓库只负责 MCP 工具协议和业务白名单。

## 客户端

```python
from mcp_layer.streamable_http_client import call_remote_tool_sync

result = call_remote_tool_sync(
    "get_public_observations",
    {"job_ref": "job_demo"},
    base_url="http://127.0.0.1:8765/mcp",
)
```

`get_public_observations` 仅接收 `job_ref`。示例中的 `job_demo` 没有登记时会返回 `not_ready`。读取实际观测需要使用当前服务进程中已就绪的任务编号。`role` 用于 `retrieve_public_knowledge` 等声明了该参数的工具。

`mcp_layer.client.client` 默认使用本地注册表。启动客户端前把 `MCP_TRANSPORT` 设为 `streamable-http`，用 `MCP_STREAMABLE_HTTP_URL` 指定服务地址。两条路径共享 `call_tool(name, arguments)` 调用方式。远程可用的工具以 [服务端注册](../mcp_layer/server.py) 或 `tools/list` 的结果为准。`get_job_status`、`propose_workflow_recovery` 和 `apply_workflow_recovery` 目前只在本地表中。
