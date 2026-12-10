# 历史条件提取与复核

该流程用于离线整理课程历史知识库，不是待测函数的检测内核。
它只处理已准备历史索引中的记录，遵守训练/测试隔离；不会改变 Agent 自主工具循环。
历史材料中的代码、注释和描述均作为数据传入模型，不授予工具或执行权限。

## 输入与输出

输入包括原始历史训练集和已验证的历史索引。两者数据摘要、案例 ID 和正文必须一致。
原始资料的 `func`、`cve_desc`、`commit_message` 及历史版本说明进入提取任务；
不会把待测集、已有条件或相邻记录自动作为配对依据。
默认选择 20 条，优先覆盖不同项目和历史版本，再按源顺序补齐。

模型输出两类条件列表和 `insufficiency_reason`。每条条件包含：

- `statement`：可核实的历史条件总结，限定适用场景。
- `field`：`func`、`cve_desc` 或 `commit_message`。
- `excerpt`：指定字段中的连续原文，不允许改写、拼接或省略。

每类最多 6 条。程序拒绝未知字段、空白内容、重复条件、错误字段和不在原文中的摘录。
安全条件不能仅引用漏洞描述猜测修复。两类都为空时必须说明依据缺口。
程序只能校验结构和原文存在性，不能自动证明总结语义正确。

## 准备和模型调用

在仓库根目录、已安装项目依赖的环境中操作。以下命令使用 RAG 模块说明中的
`work/bge-venv` 环境；条件提取本身不依赖 BGE 模型。示例中的数据和索引须事先准备。

```powershell
$env:PYTHONPATH = (Join-Path (Get-Location).Path 'backend')
$env:PYTHONIOENCODING = 'utf-8'
& .\work\bge-venv\Scripts\python.exe -m app.rag prepare-conditions data/course/knowledge.jsonl storage/rag/history-v2/index.json data/course/conditions-v1 --limit 20
```

任务目录必须尚不存在；已经准备好时不必重复执行。
调用前设置 `FVA_CONDITION_MODEL`；未设置时使用 `FVA_MODEL`。
与主项目一致：模型名以 `deepseek-` 开头且设置了 `DEEPSEEK_API_KEY` 时，使用 DeepSeek 服务；
否则使用 `OPENAI_API_KEY` 和可选的 `OPENAI_BASE_URL`。`mimo-` 模型请求中关闭思考模式。
应用不会自动读取 `.env`。
API 密钥通过环境变量提供，不写入源码、候选结果或复核文件。

```powershell
& .\work\bge-venv\Scripts\python.exe -m app.rag extract-conditions data/course/conditions-v1
& .\work\bge-venv\Scripts\python.exe -m app.rag condition-status data/course/conditions-v1
```

这是实际模型 API 调用，会产生服务用量。默认每条最多尝试 2 次，每次输出上限 4096 token，
超时 90 秒。底层客户端不再隐式重试。只有已准备的任务会发送，未配置模型时明确失败。
`--attempts` 范围 1–3；`--max-chars` 默认 60000，约束序列化输入字符数而非 token 数。
超长资料标记 `input_too_large`，不截断正文后伪装完整分析；需另行分段设计或人工整理。

结果逐条原子保存。重复运行跳过已有成功候选和已有失败记录；显式加 `--retry-failed`
只重试失败项。发送请求前先记录 `in_progress`；如果进程退出或回答保存失败，下次运行
保留该状态，不自动再次调用。先核对服务用量和本地结果，确认允许重新发送后再加
`--retry-interrupted`。重新发送可能重复计费；本流程不承诺服务端恰好执行一次。
存在未处理的 `in_progress` 时，提取命令返回非零退出码。
更换模型、服务、提示词或输入长度配置需要新任务目录。
同一任务目录通过进程锁互斥，提取、导入、状态导出和复核导出不能同时执行。
进程结束后系统自动释放锁；保留的 `.conditions.lock` 文件不表示仍被占用，不要删除它。
模型服务账号限额、认证失败等由调用结果记录，不修改环境绕过。
模型异常只保存简化错误类型，不保存可能包含请求头的异常正文。

## 状态与文件

| 状态/文件 | 含义 |
| --- | --- |
| `not_started` | 尚未处理，不代表依据不足 |
| `in_progress` | 请求已登记但结果未落盘；恢复时视为结果未知，需明确授权重试 |
| `failed` | 调用、格式或长度检查失败，不代表函数安全 |
| `needs_review` | 已通过结构与原文校验，仍须核对语义 |
| `insufficient_evidence_candidates` | 待复核结果中两类条件都为空且说明了原因的数量；与 `needs_review` 重叠 |
| `manifest.json`、`requests.json` | 冻结的数据版本、任务和材料 |
| `results/*.json` | 每条候选、来源方式、配置、尝试次数、摘要或错误 |
| `review.txt` | 可直接阅读的条件与依据对照 |
| `review-template.jsonl` | 可重新生成的复核模板，不要直接在这个文件上长期保存决定 |

`condition-status` 不调用模型。已经生成的摘要用于发现意外改动，不是身份认证或数字签名。
所有这些文件放在被 Git 忽略的 `data/` 下，不作为项目代码提交。

## 导入其他方式整理的候选

可以导入人工整理或其他模型生成的草稿，以便使用同一套原文校验和复核步骤。
输入 JSONL 每行只有 `case_id` 和 `proposal`，其中 `proposal` 使用上述模型输出格式。

```powershell
& .\work\bge-venv\Scripts\python.exe -m app.rag import-conditions data/course/conditions-v1 data/course/condition-drafts-v1.jsonl --producer '实际整理工具或人员标识'
```

导入草稿与直接调用模型是两种候选生成方式，应分别使用新建任务目录。
示例中的 `producer` 须替换为实际整理工具或人员标识，以保留真实来源。
导入结果标记为 `imported_draft`，不能宣称经过 API 自动提取。
导入前校验整份文件，拒绝重复 ID、未知 ID 或与已有检查点冲突的内容。
重试时只跳过来源标识、配置和候选内容都相同的已导入记录，继续保存剩余记录；
已有模型调用结果或不同草稿不会被覆盖。
这一入口也不自动批准候选。实际历史标注与合成测试材料分别保存。

## 复核与导出

先阅读 `review.txt`，重点核对：

1. 条件是否描述漏洞所需场景，而不仅是“会崩溃”等后果？
2. 原文是否足以支持总结，而非只是包含相关词？
3. 是否把修复说明误写成漏洞版代码已经具有的保护？
4. 是否把注释、禁用代码或 `max` 之类操作误当成已生效的上界检查？
5. 是否把单个检查扩展为整个函数安全？缺少调用方或辅助函数语义时，应明确保留限制。

复制模板为独立的决定文件：

```powershell
Copy-Item data/course/conditions-v1/review-template.jsonl data/course/conditions-v1/reviews.jsonl
```

逐条填写 `reviewer`、`note`，并设置 `decision`：

- `pending`：尚未复核，不导出。
- `accept`：认可非空候选条件。
- `accept_empty`：明确认可“资料不足，不能提取条件”的空结果。
- `reject`：不认可候选，不导出。

不要改动 `case_id` 和 `result_digest`。结果变化后旧决定会被拒绝，应重新复核。
复核者名称用于记录，不提供身份认证。需要修改条件时在新任务目录导入修订草稿，重新校验与复核。

```powershell
& .\work\bge-venv\Scripts\python.exe -m app.rag export-conditions data/course/conditions-v1 data/course/conditions-v1/reviews.jsonl data/course/annotations-reviewed-v1.jsonl
```

输出格式可由 `prepare --annotations` 导入，并附带 `.review.json` 保留复核决定和摘要。
两个文件先在目标目录所在文件系统内暂存，再先发布复核记录、后发布标注文件。
写入或发布中断后可用完全相同的参数重试，内容相同的半份产物会被补齐；
内容冲突或已经完整导出的目标不会被覆盖，应使用新文件名。
发布使用文件硬链接，需要本地支持硬链接的文件系统（例如 NTFS）。
导出文件只含本批已接受的记录，不会自动合并旧标注或修改正在使用的案例索引。
更新全库前应按 case_id 合并需要保留的已复核标注，避免丢掉其他批次的成果。
索引的 `annotated_records` 统计非空条件，已经复核但为空的状态须查看复核记录，不能混同未处理。

更改标注会改变案例索引版本。先在新版本目录准备案例并构建对应向量，使用 `search --explain`
验证成功后，停止服务，同时切换 `FVA_RAG_INDEX` 与 `FVA_RAG_VECTORS` 后再启动。
保留旧版本文件便于回退；构建失败时继续使用原来的一套路径。
当前向量绑定完整源索引版本，不能直接修改旧 JSON 后继续使用旧向量目录。
本流程不会自动重建全库向量。

## 验证范围

`tests/test_rag_conditions.py` 使用合成材料与假模型验证数据隔离、引用校验、错误分类、
重试、断点续跑、版本变化、超长输入、人工决定和原有标注导入兼容性，不调用模型 API。
真实 API 的格式遵循、条件质量、费用与稳定性需在配置实际服务后，用小批量材料单独验证。
