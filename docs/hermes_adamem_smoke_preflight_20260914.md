# HermesNative + AdaMem Smoke Preflight

Status: `ready for provider smoke`

本检查不调用 provider。它验证要使用 `HermesNative + AdaMem` 这一名称，是否真的存在可绑定、
可审计的 Hermes 原生 semantic extraction policy hook。

## Result

`accepted`: `True`
`block_reasons`: `none`

## Evidence

- capability registry 将 `hermes-native-semantic-v1 × extraction × semantic` 标为 `policy_hook=True`，并且该 capability 的 evidence hook 为 `True`。
- runtime adapter、Hermes background review 和 immutable policy transport 的检查结果为 `True`、 `True`、`True`。
- legacy bridge 是否仍包含 Mem0Flat AdaMem binding 仅作隔离检查：`True`。 原生 condition 不经过该 bridge binding。

## Required Before Smoke

只有本 preflight 通过后，才能运行 Semantic、EP、PC、PG 四类 representative smoke。 smoke 必须保存 binding receipt，并验证只改变 `semantic × extraction`。
