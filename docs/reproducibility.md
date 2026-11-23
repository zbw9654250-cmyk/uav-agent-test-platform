# 复现说明

最小复现不需要 GPU：

```bash
python -m unittest discover -s tests -v
python examples/mock_demo.py
python scripts/verify_mixed120.py benchmark/mixed120
```

模型联调需要一个 OpenAI 兼容 `/v1/chat/completions` 服务。真实 SITL 联调需要 Linux/WSL、ArduPilot Plane、JSBSim 和 `pymavlink`。这些依赖不随仓库发布，运行路径通过环境变量注入。

公开 smoke 记录只用于确认 plan 校验、工具白名单、结构化交接和隐私过滤逻辑。它不等同于独立留出集上的飞行性能或故障诊断精度。
