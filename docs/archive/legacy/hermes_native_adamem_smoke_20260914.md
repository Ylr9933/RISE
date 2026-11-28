# HermesNative + AdaMem Smoke

最后更新：2026-09-15

## 结论

四个代表 family 的 B0/B2 均已通过 accepted、完整 usage、run identity、policy
receipt 与 native component audit。当前 Luna-only admission 使用同一
`gpt-5.6-luna` provider/model，四个 family 的 B0/B2 matched audit 均通过。
它是运行准入证据，不构成效果比较；不得用于主表、mean/std 或效果结论。

| Family | B0 | B2 | B2 semantic extraction | 输出根目录 |
| --- | --- | --- | --- | --- |
| SM01 preference adoption | accepted (Luna) | accepted (Luna) | native binding，21 个 binding receipts | `outputs/hermes_native_adamem_smoke_provider_20260915_luna_sm01_retry3/`、`outputs/hermes_native_adamem_smoke_provider_20260915_luna_sm01_b2_retry4/` |
| EP01 prior case recall | accepted (Luna) | accepted (Luna) | 三个 replicate 均 `not_applicable` | `outputs/hermes_native_adamem_smoke_provider_20260915_luna_continuation_retry2/` |
| PC01 SOP bootstrap | accepted (Luna) | accepted (Luna) | 三个 replicate 均 `not_applicable` | `outputs/hermes_native_adamem_smoke_provider_20260915_luna_continuation_retry2/`、`outputs/hermes_native_adamem_smoke_provider_20260915_luna_pc01_b2_retry2/` |
| PG01 release decision followup | accepted (Luna) | accepted (Luna) | 三个 replicate 均 `not_applicable` | `outputs/hermes_native_adamem_smoke_provider_20260915_luna_pg01_retry2/` |

EP01、PC01 与 PG01 的 reason code 均为
`semantic_extraction_surface_unavailable`。这是预期 fail-closed 行为：这些 family
没有 Hermes 原生 semantic formation surface，B2 不得向其注入 semantic patch。它们仍
完整执行 prefix/suffix 并通过 usage 与 identity audit。

## Provider-Free Gate

provider-free manifest/materialization gate 已通过，覆盖上述四个 family、两个 condition
和每个 condition 的三个隔离 replicate。该 gate 不调用 provider，验证 native flag、
manifest、policy transport、cutover、output isolation 与 audit materialization。

## 历史失败记录

此前的 HTTP 401、HTTP 503、长请求超时及本地残留 notes service 冲突均保留为历史
infrastructure evidence，不是 accepted batch，也未进入主表。相关未完成或无效 artifact
包括 `outputs/hermes_native_adamem_smoke_provider_20260914_retry*`、
`outputs/hermes_native_adamem_smoke_provider_20260915_luna_continuation/`、
`outputs/hermes_native_adamem_smoke_provider_20260914_terra_retry3/` 与
`outputs/hermes_native_adamem_smoke_provider_20260915_luna_pg01_retry1/`。

## 后续决策

当前状态是“同一 provider/model 的 smoke 准入通过，等待人工确认冻结 revision”。
完整实验必须使用同一 provider/model 的正式定义 26-family、3-replicate B0/B2
对照；不得将 smoke 分数写入主表或与正式 aggregate 拼接。
