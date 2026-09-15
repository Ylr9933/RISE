# Test Layout

测试按架构职责组织，测试文件名仍保持原有命名，便于从生产模块反查。

```text
tests/
├── core/                       # 跨层 contract、runtime primitive、evidence 与基础模型
├── components/
│   ├── extraction/             # semantic extraction、Mem0-flat、writeback
│   ├── persistence/            # admission、mutation、commit、receipt、executor
│   └── thin_layer/             # organization/retrieval/exposure/use 的现有薄层适配
├── hosts/                      # Hermes、PAST-Bench 与 host integration
├── experiments/
│   ├── adamem/                 # AdaMem 当前实验协议、launcher、audit、preflight
│   └── base_memory/            # AllMemoryOff、HermesNative、Mem0Static baseline
└── quality/                    # architecture、import、secret、preflight 等质量门
```

`tests/conftest.py` 只提供 active tests 的 repository path setup，不属于生产运行时依赖。

```bash
.venv/bin/pytest -q
.venv/bin/pytest -q tests/components
.venv/bin/pytest -q tests/experiments/adamem
.venv/bin/pytest --collect-only -q
```
