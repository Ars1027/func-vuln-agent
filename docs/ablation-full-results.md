# 三组消融全量实验结果（150 对 / 300 样本）

> 日期：2026-12-27
> 数据：课程 `test.jsonl`（150 对 / 300 条，SHA-256 `468950573987fab70cd97edd8b48b08b6b2163520c1746038b816cbd34f8f843`）
> 评分：课程 `evaluation.py` 的 `evaluate()` 原函数
> 口径：按 `docs/evaluation.md` 的 P-C / P-V / P-B / P-R、误报（P-V+P-R）、漏报（P-B+P-R）与 A–D 等级

## 一、最终结果

| 实验 | P-C | P-V | P-B | P-R | 误报 | 漏报 | 等级 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| function_only（本轮全量） | 25 | 88 | 30 | 7 | 95 | 37 | **B** |
| rag_context（本轮全量） | 48 | 63 | 32 | 7 | 70 | 39 | **A** |
| conditions（复用 `docs/evaluation.md` 原版全量） | 52 | 35 | 53 | 10 | 45 | 63 | **A** |

- `function_only`、`rag_context` 两组为本次在 150 对全量上实际运行；`rag_context` 300/300 全部完成（缺 0）。
- `conditions` 行直接复用 `docs/evaluation.md` 中 DeepSeek V4.1 Flash high（原版）的 150 对全量结果（P-C 52 / A），本轮未重跑。

## 二、口径说明（重要）

- `function_only` / `rag_context`：模型 `deepseek-v4.1-flash`，经本机 WorkBuddy 账号的 OpenAI 兼容桥接调用；思考强度 high；模型/工具上限 28/32；单样本时限 900 秒；`function_only` 并发 8，`rag_context` 并发 2。`rag_context` 使用 FTS5 历史检索（`knowledge.jsonl` 建库，SHA-256 `1b2853c09ac10b5b60d8e995cbf4461b65414dcf90e0cc5086b788caeae1aaaa`）；`function_only` 只有 `finish` 工具，不检索、不读仓库（全量实测工具调用 0 次）。
- 提示词按模式选择：`backend/app/agent/runner.py` 的 `_prompt` 会先为 `function_only`、`rag_context` 返回各模式的专用提示词，之后才检查 `prompt_version`；实验只把 `conditions-v3` 写入统一配置，这两个实验组实际并未使用它。只有 `conditions` 模式使用版本化提示词，`conditions-v3` 的描述仅适用于复用的 `conditions` 行。
- `max_output_tokens=2048` 只是传给模型接口的请求值，不能当作实际生效的每次输出上限：`function_only` 每条样本只调用模型一次，300 条中仍有 228 条 `output_tokens>2048`，最大为 50,227。WorkBuddy 返回的 completion token 口径可能包含推理输出，留存数据无法区分；本报告只把 2048 记为请求配置，成本表使用网关实际返回的 token 数。
- `conditions` 行（复用）：来自 `docs/evaluation.md` 原版 DeepSeek high 官方渠道全量（`conditions-v3`、FTS5、28/32、并发 2）；限时以 300 秒为基准，其中 1 条样本延长到 600 秒后完成。它与本轮两组在模型服务渠道、版本、提示词/预算及超时上有差异，严格说不是同配置三臂对照；按本次任务要求只补跑两组、复用该结果。
- 课程等级规则：A≥30、B 25–29、C 20–24、D<20（按 P-C）；`P-R > P-C/2` 降一级。`function_only` P-C 25 → B；`rag_context` P-C 48 → A（P-R 7 ≤ 24 不降级）；`conditions` 52 → A。

## 三、两层比较

**Q1：function_only → rag_context（加入历史漏洞检索 + 自主读取仓库）**

- P-C：25 → 48，**+23 对**（150 对中正确区分由 16.7% 升至 32.0%）。
- P-V：88 → 63（-25），P-B：30 → 32（+2），P-R：7 → 7（0）；误报 95 → 70，漏报 37 → 39。
- 逐对转移（150 对）：

| function_only \ rag_context | P-C | P-V | P-B | P-R |
| --- | ---: | ---: | ---: | ---: |
| P-C | 13 | 7 | 5 | 0 |
| P-V | 21 | 50 | 11 | 6 |
| P-B | 12 | 4 | 13 | 1 |
| P-R | 2 | 2 | 3 | 0 |

**典型案例复核（Q1）**：

- **改善（P-V → P-C）**：`idx=195230`（target=1）与 `idx=222737`（target=0），同为函数 `pjmedia_rtcp_xr_rx_rtcp_xr`。`function_only` 对两版都判 1；`rag_context` 判 1/0。后者对修复版的理由补充了 `pjmedia/include/pjmedia/rtcp_xr.h` 的结构体打包尺寸与 `pjmedia/src/pjmedia/rtcp.c` 调用方长度检查，说明各类块的读取都受缓冲区边界约束；只看函数的 `function_only` 没有这些调用方与头文件证据，仍把修复版判为有漏洞。
- **退化（P-C → P-B）**：`idx=196894`（target=1）与 `idx=247755`（target=0），函数 `InvertibleRWFunction::CalculateInverse`。`function_only` 判 1/0；`rag_context` 对两版都判 0，漏洞版由正确变为漏报。`rag_context` 对漏洞版的理由认为现有盲化与最终 `ApplyFunction(y) != x` 复验已足够；`function_only` 对修复版的理由则已识别该函数包含 CVE-2015-2141 的修复。
- **复核步骤**：在课程 `test.jsonl` 中按相邻两条记录配对（`target=1` 为漏洞版、`target=0` 为修复版），核对上述 idx；分别从 `G1-function_only/result.jsonl`、`G2-rag_context/result.jsonl` 读取 `prediction`，从 G1 的逐样本 JSON 与 `G2-accumulated-reports.json` 读取完整 `reason`、证据位置和测量值。完整摘录与边界见 `docs/full-project-report.md` 的 5.4 节。

**Q2：rag_context → conditions（加入条件补全与反证检查）**

- 按表格数字：P-C 48 → 52，**+4 对**；P-V 63 → 35（-28），P-B 32 → 53（+21），P-R 7 → 10（+3）；误报 70 → 45，漏报 39 → 63。
- 该比较的两行来自不同运行口径（见第二节），只能作为按文件数字的参考对照。由于 `conditions` 的逐样本预测未随文件提供，未做逐对转移统计。

## 四、执行情况与成本

成本口径：下面的调用数、token 与样本耗时均只统计每条样本**最终成功**的那次 measurement，不含失败尝试；样本耗时之和不是墙钟时间。

- **function_only 全量**：300/300 完成，无失败尝试。300 次模型调用、0 次工具调用、输入 688,134 tokens、输出 2,849,882 tokens；样本耗时之和 22,830.7 秒（并发 8 下墙钟约 50 分钟）。
- **rag_context 全量**：300/300 完成。模型调用 6,885 次、工具调用 6,556 次、输入 103,551,645 tokens、输出 9,665,235 tokens、样本耗时之和 132,579.1 秒（292/300 条成功测量含 token 数值，其余为 null）；并发 2，run1 启动到 run9 完成累计墙钟约 36 小时。
- **失败与重试（另计）**：`artifacts/ablation_full/tasks.sqlite3` 的 9 个续跑任务共有 1,342 条输入记录 = 300 条最终成功（300 个不同 idx）+ 1,042 条失败尝试。错误码：`interrupted` 894、`snapshot_export_failed` 42、`model_failed` 33、`timeout` 16、`function_not_found` 16、`function_scan_limit` 16、`storage_quota_exceeded` 10、`repository_fetch_failed` 10、`snapshot_too_large` 4、`repository_fetch_timeout` 1。失败尝试的输入/输出 token 字段全部缺失（不能按 0 计）；其中 1,034 条留有调用数与耗时：模型调用 566、工具调用 536、样本耗时之和 34,323.2 秒；另 8 条这三项也缺失。把已记录的失败项与成功项相加，模型调用为 7,451（1,334 条有值）、工具调用为 7,092、样本耗时之和为 166,902.4 秒；token 仍只有 292 条成功样本的数值，完整失败重试的 token 成本未留存。
- **运行过程**：rag_context 共分多轮续跑完成（run1–run9）。期间遇到 WorkBuddy 额度耗尽（切换至账号池中另一个账号续跑）、快照存储字节/条目配额、Linux 等仓库的跨平台大小写冲突路径、大文件扫描上限、课程函数提取兼容与大快照上限。
- **本地实验改动（未随本 PR 提交）**：`main @ 05020ea` 不读取本轮用到的 `FVA_MODEL_BASE_URL`、`FVA_MODEL_API_KEY`、`FVA_REASONING_EFFORT`、`FVA_STORAGE_MAX_BYTES`、`FVA_STORAGE_MAX_ENTRIES`、`FVA_MAX_SNAPSHOT_BYTES`、`FVA_MAX_FILE_BYTES`、`FVA_ALLOW_COURSE_EXTRACTOR_OMISSIONS`、`FVA_SKIP_CONFLICTING_PATHS`、`FVA_SKIP_NON_CODE_INVALID_PATHS`。它们只在实验时的未提交本地补丁中生效：`runner.py` 接入桥接地址/密钥与 `reasoning_effort`；`main.py` 读取上述配额/容错变量；`repository/adapters.py`、`gitclient.py`、`locate.py`、`tools.py` 增加全局条目上限、大小写冲突路径跳过和定位扫描字节上限。直接设置这些变量不会让干净 `main` 生效，需另行实现同等改动或在包含这些能力的版本上重跑。涉及配额与跳过的开关不修改提示词、工具 API 或评分规则，但**会改变快照物化时导出的文件集合**（跳过冲突/非法路径可能少少量文件）。完整清单见报告 5.6 节。

## 五、产物

```text
artifacts/ablation_full/
  G1-function_only/        # result.jsonl, configuration.json, measurement_totals.json, 300 个逐样本 json
  G2-rag_context/          # result.jsonl (300), reports.json, measurements.json, task.json, evaluation.json
  G2-accumulated-reports.json   # 300 份 rag_context 报告累积
  final_counts.json        # 三组计数
  tasks.sqlite3            # 各轮任务库
  g2_run*.log / g2_task_id_run*.txt  # 续跑记录
```

脚本（`D:\Program Files (x86)\deepseek\data\ablation\`）：`merge_g2_all.py`、`make_full_report.py`、`run_g2_full.py`、`resume_g2_v*.py`、`prefill_parallel.py`；桥接 `D:\Program Files (x86)\deepseek\data\wbbridge\bridge.mjs`。
