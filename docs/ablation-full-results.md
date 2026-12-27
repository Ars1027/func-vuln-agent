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

- `function_only` / `rag_context`：模型 `deepseek-v4.1-flash`，经本机 WorkBuddy 账号的 OpenAI 兼容桥接调用；思考强度 high；`conditions-v3` 提示词；FTS5 历史检索（`data/knowledge.jsonl` 建库，SHA-256 `1b2853c09ac10b5b60d8e995cbf4461b65414dcf90e0cc5086b788caeae1aaaa`）；模型/工具上限 28/32；单样本时限 900 秒；`function_only` 并发 8，`rag_context` 并发 2。
- `conditions` 行（复用）：来自 `docs/evaluation.md` 原版 DeepSeek high 官方渠道全量（`conditions-v3`、FTS5、28/32、单样本 300 秒、并发 2）。它与本轮两组在模型服务渠道、版本与超时上有差异，严格说不是同配置三臂对照；按本次任务要求只补跑两组、复用该结果。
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

**Q2：rag_context → conditions（加入条件补全与反证检查）**

- 按表格数字：P-C 48 → 52，**+4 对**；P-V 63 → 35（-28），P-B 32 → 53（+21），P-R 7 → 10（+3）；误报 70 → 45，漏报 39 → 63。
- 该比较的两行来自不同运行口径（见第二节），只能作为按文件数字的参考对照。由于 `conditions` 的逐样本预测未随文件提供，未做逐对转移统计。

## 四、执行情况与成本

- **function_only 全量**：300/300 完成，0 失败。300 次模型调用、0 次工具调用、输入 688,134 tokens、输出 2,849,882 tokens；样本耗时之和 22,830.7 秒（并发 8 下墙钟约 50 分钟）。
- **rag_context 全量**：300/300 完成。模型调用 6,885 次、工具调用 6,556 次、输入 103,551,645 tokens、输出 9,665,235 tokens、样本耗时之和 132,579 秒（292/300 条测量含 token 数值）；因多轮中断/续跑，累计墙钟约 36 小时。
- **运行过程**：rag_context 共分多轮续跑完成（run1–run9）。期间处理了：WorkBuddy 额度耗尽（切换至账号池中另一个账号续跑）、快照存储字节/条目配额、Linux 等仓库的跨平台大小写冲突路径（启用 `FVA_SKIP_CONFLICTING_PATHS` 跳过冲突项导出）、大文件扫描上限（`FVA_MAX_FILE_BYTES=16MiB`）、课程函数提取兼容（`FVA_ALLOW_COURSE_EXTRACTOR_OMISSIONS=1`）、大快照上限（`FVA_MAX_SNAPSHOT_BYTES=4GiB`）。这些开关只影响快照物化/定位容错，不改提示词、工具语义与评分规则。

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
