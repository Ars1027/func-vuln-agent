# 课程历史资料索引

在仓库根目录设置 `PYTHONPATH=backend` 后执行：

```shell
python -m app.rag.catalog build data/knowledge.jsonl storage/history.sqlite3
python -m app.rag.catalog search storage/history.sqlite3 openssl --limit 2
```

构建使用 SQLite FTS5 对项目名、CVE、CWE、课程漏洞描述和提交说明建立全文索引。
每条结果保留原始记录和输入文件行号。构建输出训练文件 SHA-256、记录数和不同 idx 数。
使用同一输入文件重建时行号稳定。重复 idx 对应的原始行分别保存。
查询支持 `--exclude-commit` 加完整历史提交 ID；过滤发生在排序取前若干条之前。

测试集缺少历史字段，作为构建输入会报错。构建成功后才替换目标数据库。
该命令供离线资料核对使用，不自动将相邻记录配成同一函数的修复对。

库内以项目、提交、文件字段、CVE 和规范化函数声明分组，仅在组中恰有一条漏洞记录
和一条修复记录时登记配对。历史数据验证得到 3,446 个这样的候选对。
HistoricalRetriever 接受当前课程修复提交的完整或缩写 SHA，
在排序前排除同提交记录。条件来自成对记录中能直接引用的描述句或修复说明，
保留字段与原始行号；未确认配对的单行记录仅提供原文。

## 原版 conditions-v3 课程配置

服务默认使用 `FVA_RAG_BACKEND=fts5` 和 `FVA_PROMPT_VERSION=conditions-v3`。
将 `FVA_HISTORY_INDEX` 指向上面建立的 SQLite 文件。批量上传使用
`POST /api/batches` 和 `mode=conditions`。单条检测先用 `POST /api/snapshots` 准备快照。
服务保存准备请求的提交来源，对父版本同样排除修复提交。提交和选版信息留在服务端。
对没有准备记录的直接输入，FTS5 检索无法确定排除范围，调用检索会返回依赖错误。

原始实验使用 `deepseek-v4.1-flash`，思考强度为 `high`，temperature 为 0，最多输出 2048 tokens，
模型调用上限为 28 次，仓库及检索工具调用上限为 32 次。每函数限时 300 秒；
有一条样本在限时放宽到 600 秒后完成。正式评测设置以下版本标记并使用相同的课程文件。

| 环境变量 | 原始实验取值 | 指纹来源 |
| --- | --- | --- |
| `FVA_DATA_VERSION` | `468950573987fab70cd97edd8b48b08b6b2163520c1746038b816cbd34f8f843` | 课程 test.jsonl 的 SHA-256 |
| `FVA_INDEX_VERSION` | `1b2853c09ac10b5b60d8e995cbf4461b65414dcf90e0cc5086b788caeae1aaaa` | 建库输入 knowledge.jsonl 的 SHA-256 |

使用[课程评分入口](../../../docs/course-requirements.md#正式结果评分)对原始的 300 条留存预测重新计分，
150 对中 P-C 为 52、P-V 为 35、P-B 为 53、P-R 为 10，等级为 A。
