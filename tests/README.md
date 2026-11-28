# 测试布局和运行

`tests/legacy/` 保留原有测试路径名称，其中包含 RSIMem 的记忆生命周期、宿主集成和实验测试。默认测试会收集该目录。`tests/core/`、`tests/benchmarks/`、`tests/hosts/`、`tests/experiments/` 和 `tests/quality/` 也包含 RSIMem 测试，`tests/rise/` 包含 RISE 测试。

使用 Python 3.11、项目测试依赖和仓库中的 PAST-Bench 运行：

```bash
uv run --python 3.11 --extra test --with ./benchmarks/past-bench pytest -q
```

测试使用 vendored Hermes 源码。需要真实服务或额外外部资源的测试可能跳过，跳过原因可通过 `pytest -rs` 查看。完整实验还需要对应模型服务和数据，参见项目运行文档。
