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
    {"job_ref": "job_demo", "role": "diagnoser"},
    base_url="http://127.0.0.1:8765/mcp",
)
```

`mcp_layer.client.client` 默认使用本地注册表。把 `MCP_TRANSPORT` 设为 `streamable-http` 后，它会通过远程 MCP 服务调用同一组工具，角色代码不需要改调用形状。
