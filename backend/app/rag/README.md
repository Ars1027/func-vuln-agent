# 历史案例条件与向量检索

默认配置使用[原版 FTS5 课程历史检索](FTS5.md)。本页介绍可选的 BGE 后端。

设置 `FVA_RAG_BACKEND=bge` 后，服务使用本地 BGE 向量召回与 BM25 重排，通过异步
`search_cases(query, limit)` 返回共享类型 `HistoricalCase`。
`CaseStore` 只负责案例索引读取、校验和 BM25 统计，不提供独立检索入口。
`HybridRetriever` 执行完整检索流程。切换后端后需要重启服务。

## 环境与模型

本地 BGE 的验证环境为独立 Python 3.12 环境。在仓库根目录执行，
已有环境时跳过 `uv venv`：

```powershell
uv venv --python 3.12 .\work\bge-venv
uv export --locked --format requirements-txt --no-hashes --output-file work/bge-core-locked.txt
uv pip install --python .\work\bge-venv\Scripts\python.exe -r work/bge-core-locked.txt -r requirements-rag.txt
$env:PYTHONPATH = (Join-Path (Get-Location).Path 'backend')
$env:PYTHONIOENCODING = 'utf-8'
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
```

`storage/models/bge-small-en-v1.5` 须包含事先下载的完整 SentenceTransformer 模型。
运行时只加载本地文件，不执行远程模型代码。嵌入模型与条件提取及 Agent 的对话模型独立。
仅执行数据整理或条件提取不需要加载 BGE。

## 历史资料准备

历史训练集放在 `data/course/knowledge.jsonl`；待测集只用于重叠排除，
不进入索引。以下路径均为本地示例，不随仓库分发。

历史知识库与待测输入的规则不同，见[课程要求](../../../docs/course-requirements.md#历史知识与待测样本隔离)。
课程历史记录允许保留漏洞/修复版本及描述；正文中的 `Historical version` 来自训练记录的
`target` 标注，不是当前待测样本的标签，也不表示已经通过仓库版本核验。
待测样本的标签、另一版本和修复说明仍不能进入检测上下文；正式建库须完成待测重叠排除。

`prepare` 原样保留课程文件的 `func`，不会根据 `commit_url` 下载仓库、替换函数或证明
函数与该提交/父提交一致。待测样本的指定版本获取与函数一致性检查由仓库准备模块负责。
若历史资料存在函数与标注或提交不一致的具体记录，应保留来源、人工核对并在澄清前排除该记录，
不能仅凭版本标签认定某个保护条件成立。

```powershell
& .\work\bge-venv\Scripts\python.exe -m app.rag prepare data/course/knowledge.jsonl storage/rag/history-v2 --course-history --exclude data/course/test-exclusion.jsonl
```

输出目录必须尚不存在。目录包含 `cases.jsonl`、`index.json` 和 `audit.json`，
分别保存标准案例、带版本信息的案例索引、数量和来源审计记录。
`--limit 20` 用于小规模验证，但仍检查完整输入文件。

- 保留函数、漏洞描述和提交说明原文，项目、CVE/CWE 等放在正文。
- case_id 使用原始记录的 SHA256；source 包含文件名、文件摘要和原始行号。
- 仅去除完全相同的记录；缺失值和字面文本 `None` 不作为说明材料。
- `--exclude` 按提交 SHA、URL 或去掉空白后的相同函数排除重叠。
  这是建库时的排除，不是每次查询根据当前样本动态过滤。新增待测范围需要重新准备索引。
  检查可能排除无关但代码相同的函数，也不能识别所有改写克隆。
- 不自动将相邻记录或同一提交下的函数配成修复对。
- 未提供排除文件时审计报告记录未检查；`--course-history` 是调用者的来源确认，
  文件格式本身不能证明训练/测试归属。

已有整理好的五字段案例 JSONL 也可以用 `build` 导入。输出文件必须尚不存在，
程序拒绝覆盖已有索引；发布要求本地文件系统支持硬链接（例如 NTFS）：

```powershell
& .\work\bge-venv\Scripts\python.exe -m app.rag build data/history-reviewed.jsonl storage/rag/index.json --dataset-kind course_history --data-version course-history-v1
```

字段为 `case_id`、`content`、`source`、`trigger_conditions`、`safety_conditions`。
`examples/rag-synthetic.jsonl` 是明确标记的合成样例，只供程序测试。
正式入口拒绝合成索引；CLI 调试须显式加 `--allow-synthetic`。

## 条件提取与标注

模型辅助提取、原文校验、人工复核和导出流程见 [条件提取说明](CONDITIONS.md)。
历史条件在建库阶段整理；检索只返回已保存条件，不在查询过程中调用大模型生成条件。
未经复核的模型候选不自动入库。真实 API 的格式遵循和条件质量须单独验证。

`prepare` 默认保留空条件，使用 `--annotations data/course/annotations-reviewed.jsonl`
可以导入已复核标注。每行格式：

```json
{"case_id":"course-<原始记录摘要>","trigger_conditions":[{"statement":"有依据的条件总结","field":"cve_desc","excerpt":"该字段中的逐字原文"}],"safety_conditions":[]}
```

field 只允许 `func`、`cve_desc`、`commit_message`；安全条件仅允许
`func`、`commit_message`。导入与模型候选共用证据校验：每类最多 6 条，
statement 最长 2000 字符、excerpt 最长 12000 字符，拒绝空白、重复和非原文摘录。
程序核对 case_id 和原始字段，自动填入 source；未知 ID 或额外字段使准备失败。
原文存在不代表总结语义正确，历史条件也不能代替当前快照证据。
更新标注会改变案例索引版本，须同步生成匹配的向量版本。

## BGE 向量召回与 BM25 重排

```powershell
& .\work\bge-venv\Scripts\python.exe -m app.rag build-vectors storage/rag/history-v2/index.json storage/rag/history-bge-v2 --model storage/models/bge-small-en-v1.5
& .\work\bge-venv\Scripts\python.exe -m app.rag search storage/rag/history-v2/index.json storage/rag/history-bge-v2 "gnutls_session_get_data buffer overflow SessionTicket" --model storage/models/bge-small-en-v1.5 --recall-k 20 --limit 5 --explain
```

构建输出目录必须尚不存在，包含 `vectors.npy` 与 `manifest.json`。
历史向量持久化保存，查询只编码查询文本；重启时加载模型和已有索引，不重新编码全库。
普通搜索返回标准案例；`--explain` 额外返回候选、分数和版本。

1. 正文分为默认 400 token 的块，重叠 32 token；重新编码后逐块校验不超过 512 token。
   长查询同样分块，保留尾部；查询加英文检索前缀，历史正文不加。
2. 向量归一化后用矩阵点积计算余弦相似度，精确扫描历史向量。
3. 同一案例多个块取最高相似度，按案例去重，召回默认 20 个候选，至少覆盖 limit。
4. 在候选内按 BM25 重排；文档频率与平均长度取自完整历史库，参数 k1=1.2、b=0.75。
   C/C++ 标识符保持完整，中文按单字与相邻双字切分。同分按余弦分数、case_id 排序。
5. 返回前 limit 个案例及条件和依据；条件标注不参与编码或排序。

余弦分数不是漏洞概率，不与 BM25 分数直接相加。
`--min-similarity` 只保留余弦分数严格大于阈值的案例；默认 0 未经过相关性校准，
无关查询仍可能有结果。空查询或无合格候选返回空列表。
非空查询即使没有可识别的 BM25 词项，也继续向量召回；此时 BM25 分数均为 0，
按余弦分数、case_id 排序。该修复将检索算法版本更新为 v2；既有向量文件可继续加载，
但固定 `FVA_INDEX_VERSION` 的部署须重新核对 `search --explain` 输出。
同一 CVE 的不同记录独立保留，尚未实现 CVE 多样性配额。

## 后端装配

正式服务启动时校验并加载案例、向量和模型；缺失、损坏或版本不匹配直接失败。
离线 UI 演示使用独立的 `app.demo`，不依赖真实索引。

```powershell
$env:FVA_RAG_BACKEND = 'bge'
$env:FVA_RAG_INDEX = 'storage/rag/history-v2/index.json'
$env:FVA_RAG_VECTORS = 'storage/rag/history-bge-v2'
$env:FVA_RAG_MODEL = 'storage/models/bge-small-en-v1.5'
$env:FVA_RAG_RECALL_K = '20'
$env:FVA_RAG_MIN_SIMILARITY = '0'
# 切换数据或配置时，让装配器记录实际版本；固定实验可设置已核对的版本。
Remove-Item Env:FVA_DATA_VERSION -ErrorAction SilentlyContinue
Remove-Item Env:FVA_INDEX_VERSION -ErrorAction SilentlyContinue
& .\work\bge-venv\Scripts\python.exe -m uvicorn app.main:build_app --factory --app-dir backend --host 127.0.0.1 --port 8000
```

不再读取 `FVA_RAG_MODE`。唯一查询命令为 `search`，参数需要案例索引和向量目录；
旧的 `search-hybrid` 命令已移除。
`FVA_DATA_VERSION` 若设置须匹配数据摘要；`FVA_INDEX_VERSION` 须为 `search --explain`
输出的检索版本，不能填案例 JSON 的源索引版本。未指定时自动写入实际版本。
模型文件、源案例、分块配置或嵌入运行库版本变化后须重建向量索引。
更新时在新目录完成案例准备与向量构建，用 `search --explain` 验证匹配后，停止服务，
同时切换案例和向量路径再启动。保留旧版本以便回退，不在运行中的索引路径上覆盖文件。
同一进程不热更新索引；返回独立对象，调用方修改不影响后续查询。
每个检索器最多执行 1 个异步检索任务、等待 4 个，超额返回 `rag_search_busy`。
等待中的任务取消后不会进入模型计算；正在计算的任务取消后仍占用执行名额，
在加载、编码或向量扫描的阶段边界检查取消信号，退出后释放名额。
当前底层模型计算不能强制中断，单次编码或矩阵运算可能持续至该步骤结束。
摘要用于检测内容变化，不提供来源认证。

Agent 对话模型配置见 [后端说明](../../../docs/backend.md)，与嵌入模型独立。
课程的 `rag_context` 和 `conditions` 两种检测方案继续使用同一检索流程；
这两种检测方案并不是两种检索算法。

## 验证

```powershell
$ragTestTemp = 'work/pytest-rag-' + [guid]::NewGuid().ToString('N')
& .\work\bge-venv\Scripts\python.exe -m pytest -q tests/test_rag.py tests/test_rag_prepare.py tests/test_rag_hybrid.py tests/test_rag_conditions.py --basetemp "$ragTestTemp" -p no:cacheprovider
```

自动测试使用合成资料、假向量和假模型，无需下载模型或调用 API。
CI 显式安装 NumPy 以运行向量测试；未安装 NumPy 时测试报依赖错误，不静默跳过。
测试覆盖来源校验、去重与排除、候选范围、重排、副本隔离、版本匹配、损坏索引、
原子发布、分块、并发、条件复核及模型连接配置。

真实检索的定向检查：

```powershell
& .\work\bge-venv\Scripts\python.exe examples/evaluate_rag.py --index storage/rag/history-v2/index.json --vectors storage/rag/history-bge-v2 --model storage/models/bge-small-en-v1.5 --queries data/course/retrieval-checks-v1.jsonl --output artifacts/rag-check-v2.json --recall-k 20
```

查询 JSONL 每行含唯一 id、group、query、expected_cve；前三项为字符串。
expected_cve 可为 null，表示不参与命中统计的控制项。脚本检查预期 CVE 存在于库中，
记录召回候选位置、重排结果、来源、版本、耗时及 Hit@1/5、MRR@5，不覆盖已有报告。
训练材料派生查询只用于定向验证，CVE 命中不等于漏洞检测准确率或泛化能力。
未知标识符缺少相关性标注，不能自动计为正确或错误；耗时是单次预热后测量。
正式效果需独立评测，不使用最终测试集调参。

## 错误处理

数据、案例、向量或模型不可用时返回 `IntegrationError`，不会填充虚构结果。
常见错误包括 `rag_prepare_failed`、`rag_index_unavailable`、`rag_vector_unavailable`、
`rag_embedding_unavailable`、`rag_invalid_query`、`rag_version_mismatch`。
条件不足是空条件列表；执行失败是错误，两者不可混同。
