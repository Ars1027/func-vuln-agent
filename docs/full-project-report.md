# func-vuln-agent 项目报告

| 项目 | 内容 |
| --- | --- |
| 项目名称 | func-vuln-agent —— 面向 C/C++ 单函数的漏洞检测 Agent |
| 代码仓库 | <https://github.com/Ars1027/func-vuln-agent> |
| 报告基线 | `main @ 05020ea`（2026-12-19）+ 未提交的实验本地改动（见 5.6）；本 PR 仅含两篇文档 |
| 报告日期 | 2026-12-27 |
| 全量实验 | 150 对（300 条）课程样本；本轮实跑 `function_only`、`rag_context`，`conditions` 复用 `docs/evaluation.md` 已有结果（未重跑） |

---

## 摘要

func-vuln-agent 是一个面向 C/C++ **单函数**的漏洞检测 Agent，服务于"给定一个函数及其对应版本，判断是否存在漏洞"的课程任务。系统基于 Python + LangGraph + FastAPI + React/TypeScript 实现，核心是**条件驱动的证据补全与反证检查**：Agent 先由历史漏洞案例提出漏洞假设，将假设拆成"漏洞成立所需"的条件，再自主检索与读取当前快照代码，寻找支持证据与**反证**，最后给出 0/1 判定及可追溯的条件—证据链。

本报告在团队既有的系统设计与全量记录基础上，汇总了本次**150 对全量消融实验**的最终结果：

| 实验 | P-C | P-V | P-B | P-R | 误报 | 漏报 | 等级 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `function_only`（仅函数） | 25 | 88 | 30 | 7 | 95 | 37 | **B** |
| `rag_context`（+ 历史检索 + 自主读仓库） | 48 | 63 | 32 | 7 | 70 | 39 | **A** |
| `conditions`（+ 条件补全与反证检查） | 52 | 35 | 53 | 10 | 45 | 63 | **A** |

主要结论：

1. **历史检索 + 自主仓库读取带来显著提升**：`function_only → rag_context`，P-C 从 25 对升到 48 对（+23 对，150 对中正确区分率 16.7% → 32.0%），误报 95 → 70，等级 B → A。
2. **条件补全与反证检查**（`rag_context → conditions`，按文件数字 48 → 52，+4 对）：误报进一步降到 45，但漏报由 39 升到 63；由于 `conditions` 行为复用结果（模型渠道/时限与本次两组不同），这一比较只能作为参考对照，不能作严格因果归因。
3. 两组本轮实跑均覆盖全部 150 对（300/300 完成，无缺失），评分均用课程 `evaluation.py` 原函数复核。

---

## 1. 项目概述

### 1.1 背景与目标

课程要求构建一个基于 LLM 的 C/C++ 单函数漏洞检测 Agent：能够检索课程提供的历史 CVE 数据（RAG），在证据不足时按需读取待测函数所在仓库的上下文（调用方、被调用方、全局变量、类型、宏与辅助函数），并输出带 `idx`、判定与理由的报告；必须使用 Agent 框架实现自主推理与工具调用，不能包装商业代码分析 Agent 或使用无自主决策的固定流水线。

项目在此基础上提出**条件驱动**的检测方法：

- 不只问"这个函数像不像漏洞"，而是问"这个漏洞要成立需要哪些条件？这些条件在当前版本中是否成立？有没有代码证据能推翻它？"
- 每个条件有状态：`supported`（有支持证据）、`refuted`（有反证）、`unknown`（待确认），并引用可追溯的证据。
- 历史案例提供线索，**当前快照代码提供判断证据**；历史类比不单独证明待测条件成立。

### 1.2 总体完成情况

| 模块 | 位置 | 完成情况 |
| --- | --- | --- |
| 共享契约与数据模型 | `backend/app/schemas/` | ✅ Pydantic 严格模型、四协议适配、路径规范化 |
| 检测内核 | `backend/app/agent/runner.py` | ✅ LangGraph 自主循环、工具调度、条件/证据管理、预算与失败处理 |
| 任务 API / SSE / 持久化 | `backend/app/api/service.py` | ✅ 任务调度、SSE 事件流、SQLite、重启恢复、快照/评测/导出接口 |
| 版本快照与代码证据工具 | `backend/app/repository/` | ✅ 按 commit 选版、单版本物化、三个只读工具与函数定位 |
| 历史案例 RAG | `backend/app/rag/` | ✅ 默认 FTS5，可选 BGE+BM25；条件提取与复核流程 |
| 导出与评测 | `backend/app/evaluation/` | ✅ 两字段 JSONL 导出、课程脚本评分、结果对比、函数基线批跑 |
| GitHub Bot | `backend/app/bot/` | ✅ GitHub App webhook、PR 改动函数审查与中文回复 |
| Web 界面 | `frontend/` | ✅ React/TS 单页应用：输入、实时过程、证据报告、遥测、报告问答 |
| CI | `.github/workflows/backend.yml` | 🟡 后端 pytest/ruff 有 CI；前端暂无 CI |

### 1.3 与本报告的关系

团队已有文档 `docs/evaluation.md` 记录了早期全量实验（DeepSeek high 原版、max、MiMo、Dev30、RAG50、BGE 等）。本次工作：
- 在课程测试集（150 对；本地副本 `data/test.jsonl`，SHA-256 与文档记录一致）上**实际运行** `function_only` 与 `rag_context` 两组全量（各 300 样本）；
- 按任务要求，`conditions` 行**复用** `docs/evaluation.md` 中 DeepSeek high（原版）的 150 对全量结果，不重跑；
- 结果写入 `docs/ablation-full-results.md`，本报告为面向整个项目的汇总。

---

## 2. 需求分析与对照

| 课程要求 | 实现 | 模块 |
| --- | --- | --- |
| 基于历史 CVE 数据建 RAG | SQLite FTS5 全文索引（默认）；可选本地 BGE 向量召回 + BM25 重排；条件提取带原文出处与人工复核 | `rag/` |
| 单函数、单版本输入 | 准备层按 `target=1` 取修复提交父版本、`target=0` 取修复提交本身；Web 显式选择该提交/父提交 | `repository/prepare.py` |
| 按需读仓库上下文 | 当前快照内 `search_code`、`read_file`、`find_symbol` 三个只读工具 | `repository/` |
| 自主推理与工具调用 | LangGraph `StateGraph`：模型节点每次恰好一个工具调用，工具回填后回模型；模型自主 `finish` | `agent/runner.py` |
| 图形化 UI，单/批量 JSONL | React 单页应用，批量上传 `file` + `mode` | `frontend/` |
| 实时展示检索与读取过程 | SSE 9 类事件（状态、检索、仓库读取、条件更新、模型用量、阶段、完成、错误、任务完成） | `api/service.py` |
| 报告含 idx、判定、理由、分析记录 | `Report`：`idx`、`prediction`、`reason`、`hypotheses`、`conditions`、`evidence`、`trace` | `schemas/models.py` |
| 300 条结果导出 `result.jsonl` | `CourseExporter` 按输入顺序输出仅 `idx`、`prediction` | `evaluation/__init__.py` |
| 课程评分 | 调用课程 `evaluation.py`，统计 P-C/P-V/P-B/P-R 与 A–D | `evaluation/` |
| 无网络搜索、无额外安全知识 | 工具集无网络搜索；RAG 仅课程历史数据；只按 `commit_url` 拉代码 | `agent/`、`rag/`、`repository/urls.py` |
| 不向模型提供 diff 或另一版本 | 模型只看当前函数、当前快照，以及启用 RAG 时检索到的课程历史案例；标签、配对、选版语义留在准备/评测层 | `repository/prepare.py` |

---

## 3. 系统总体设计

### 3.1 架构

```mermaid
flowchart LR
    subgraph UI[Web 前端]
        W1[单样本/批量输入]
        W2[实时过程与报告]
        W3[报告问答]
    end
    subgraph API[FastAPI 服务]
        A1[任务 API / SSE]
        A2[SQLite 任务库]
        A3[报告讨论]
    end
    subgraph CORE[检测内核]
        C1[AgentRunner LangGraph]
        C2[条件/证据/报告模型]
    end
    subgraph DATA[知识与代码]
        D1[历史 RAG FTS5/BGE]
        D2[版本快照 Repository]
        D3[导出/评测]
    end
    subgraph EXT[外部]
        E1[LLM API]
        E2[GitHub 仓库]
        E3[GitHub App / PR]
    end
    UI --> API
    API --> CORE --> D1
    CORE --> D2 --> E2
    CORE --> E1
    API --> D3
    E3 --> BOT[GitHub Bot] --> API
```

### 3.2 检测流程

1. 输入函数原文、修复提交链接与版本选择（或课程 JSONL）；准备层解析 commit URL、按 `target` 选版、物化单版本快照并定位待测函数，返回 `DetectionInput{idx, func, snapshot_ref}`。
2. Agent 通过 `search_cases` 检索历史漏洞案例及成立条件/安全条件。
3. 条件模式下用 `update_conditions` 登记当前漏洞假设与"漏洞成立所需"条件。
4. 按证据缺口调用 `search_code`、`read_file`、`find_symbol` 取证，并主动寻找反证（长度上界检查、提前返回、检查后的数据变化等）。
5. 更新条件状态，最终 `finish(prediction, reason)` 给出 0/1 判定及理由。
6. SSE 推送每一步；完成后导出 `result.jsonl` 并用课程脚本评分。

### 3.3 三种实验模式

| 模式 | 模型可见 | 可用工具 | 用途 |
| --- | --- | --- | --- |
| `function_only` | 仅函数文本 `source_code` | 仅 `finish` | 函数基线，衡量无仓库信息的判断水平 |
| `rag_context` | 函数 + 检索到的历史案例 + 按需读取的当前快照代码 | `search_cases`、`search_code`、`read_file`、`find_symbol`、`finish` | 课程基础方案 |
| `conditions`（默认） | 以上 + 提取出的成立/安全条件 + 假设/条件机制 | 以上全部 + `update_conditions` | 条件方案（方法改进） |

三种模式共用同一 `AgentRunner` 与同一配置，仅由模式决定提示词与工具白名单。

### 3.4 接口协议与主要 API

四个协议（`backend/app/schemas/ports.py`）：`Retriever.search_cases`、`Preparation.prepare_course/prepare_snapshot`、`Repository.locate_function/search_code/read_file/find_symbol`、`ResultExporter.export`。`Services` 校验 runner 配置一致性；`app.main` 装配正式适配器，`app.demo` 用合成材料与脚本模型联调。

主要 API：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/detections` | 单条检测（已有 `snapshot_ref`） |
| POST | `/api/snapshots` | 按 `commit_url` + `revision` 准备快照 |
| POST | `/api/batches` | multipart 上传课程 JSONL（`file`、`mode`） |
| POST | `/api/reviews` | Bot 用：批量提交指定提交的多个函数，固定 `conditions` |
| GET | `/api/tasks/{id}` / `/reports` / `/measurements` | 任务状态、一致快照、逐样本测量 |
| POST | `/api/tasks/{id}/discussion` | 已完成报告问答 |
| GET | `/api/tasks/{id}/result.jsonl` | 导出两字段结果 |
| GET | `/api/tasks/{id}/events` | SSE（支持 `after_seq`/`Last-Event-ID`） |

### 3.5 数据隔离与安全

- **单版本隔离**：模型会看到当前函数、只读工具返回的当前快照代码，以及启用 RAG 时 `search_cases` 返回的课程历史案例（含案例附带的条件）；不向模型提供另一版本、Git 历史、diff、标签或修复说明。`DetectionInput` 不含 `target`、`commit_url`、`revision`。
- **RAG 隔离**：只用课程历史数据建库；待测集不进索引；FTS5 按修复提交 SHA 在排序前排除同提交历史记录。
- **提示词注入防线**：源码与检索内容放在 JSON 数据字段；测试验证其不能改变工具或输出规则。
- **网络/文件边界**：commit URL 仅接受 https 固定形态与主机白名单，DNS 公网校验后固定解析地址；快照路径规范化并拒绝越界、`.git` 与跨平台歧义路径；读取前解析真实路径确认位于快照内。
- **Bot 安全**：webhook HMAC 验签、仓库/安装/协作者校验、幂等排队；PR diff 只用于定位改动行，不进模型上下文。

---

## 4. 关键模块设计与实现

### 4.1 检测内核 `agent/runner.py`

- **图结构**：LangGraph `StateGraph`，`model` 节点要求恰好一个 `tool_call`，`tool` 节点执行后按 `finished` 条件边回到模型或结束。
- **工具集**：`search_cases(query, limit)`、`search_code(query)`、`read_file(path, start_line, end_line)`、`find_symbol(symbol)`、`update_conditions(hypotheses, conditions)`（仅 conditions）、`finish(prediction, reason)`。
- **证据管理**：运行时分配唯一证据 ID；代码证据按 `(path, start_line, end_line, content)` 去重，历史证据按 `case_id` 复用并校验来源/正文冲突；模型只能引用工具返回的 ID。`AnalysisState.valid_references` 校验条件引用假设与证据存在，且 `supported/refuted` 必须至少有一条**当前快照代码证据**。
- **提示词选择**：`function_only` 使用“仅函数文本、直接 `finish`”的专用提示词；`rag_context` 使用“可检索历史案例并读取当前代码、历史类比只提供问题线索”的专用提示词。这两条分支在 `_prompt` 中先于 `prompt_version` 返回，因此不随该配置变化。只有 `conditions` 模式使用版本化提示词：默认 `conditions-v3`，可切 `conditions-v2`、`conditions-v3-cache`、`conditions-v4-cost`；v3 的假设写明决定性问题、`refuted` 覆盖范围及 `finish` 矛盾/引用核对等规则也只适用于 conditions。
- **预算与失败**：`RunConfig` 设置模型调用上限、工具调用上限和单样本超时，并把 `max_output_tokens` 作为 `max_tokens` 传给模型接口；调用次数与超时由 runner 控制，输出 token 是否被服务端严格限制取决于渠道（本轮 WorkBuddy 实测超过该值，见 5.6）。工具失败/超时/格式错误/预算耗尽分别抛 `AnalysisError`，**不会补成 `prediction=0`**。
- **实时遥测**：每次模型调用成功后推送 `model_usage`（输入/输出/缓存 token）；各阶段推送只读 `agent_step`（prep/locate/reason/recall/probe/assess/verdict），不进入模型上下文。

### 4.2 版本快照与代码证据工具 `repository/`

- **选版**：`prepare_course`：`target=1` → `parent`，`target=0` → `commit`；`prepare_snapshot` 用显式 `revision`。父提交只读 commit 头部；多父/根提交有独立错误码；准备阶段调用 `locate_function` 校验函数一致性。
- **提交 URL**：仅 `https://<host>/<owner>/<repo>/commit/<sha>`（7–40 位 hex，可带 `.patch/.diff`），也兼容课程旧版 QEMU gitweb URL 映射到 GitHub 镜像；默认主机仅 `github.com`，可经 `FVA_REPOSITORY_HOSTS` 扩展；拒绝非 HTTPS、凭据/端口、IP 字面量、私网解析（防 SSRF），并以 `http.curloptResolve` 固定已验证地址（要求 Git ≥ 2.31）。
- **快照**：裸镜像 + `ls-tree`/`cat-file --batch` 流式物化，不 checkout、不含 `.git`、不应用 `export-ignore`；跳过符号链接与子模块；`snapshot_ref = snap-<16hex>`（由仓库+commit 派生，不带标签语义）；元数据在树外。资源配额默认：单快照 256 MiB/20 万文件、镜像与快照各 2 GiB、全局条目 20 万。本实验在本地代码中放宽了这些限制及扫描上限；相关环境变量在已提交的 `main` 中不生效，见 5.6。
- **安全**：禁用 Git 重定向/协议/凭据助手/钩子，清洗 `GIT_CONFIG_*` 等注入面；路径 `resolve()` 后校验位于快照内；拒绝 `.git`/`..`/尾随点空格等。
- **三个只读工具**：
  - `search_code`：空白折叠的**字面量**搜索（大小写敏感，不剔除注释/字符串），返回完整行与 1 起始行号，默认最多 20 个不同位置，`scope` 说明匹配数、截断与跳过原因。
  - `read_file`：按行流式读取，`end_line` 越界钳制；单文件 2 MiB、单次 400 行；先检测 NUL 与非 UTF-8；越界/过大报错。
  - `find_symbol`：按标识符边界定位 `#define`、定义、声明、调用与引用，按优先级返回；基于括号/花括号与作用域文本形态分类，非 AST。
- **"未找到" vs "执行失败"**：无匹配返回空列表；异常抛 `IntegrationError`。`locate_function` 在函数不唯一/找不到时分别报 `function_ambiguous` / `function_not_found`。

### 4.3 历史案例 RAG `rag/`

- **默认 FTS5**：`python -m app.rag.catalog build data/dataset/knowledge.jsonl storage/history.sqlite3`（课程约定路径）对项目名、CVE、CWE、漏洞描述、提交说明建 FTS5；结果保留原始记录与行号；按项目/提交/文件/CVE/规范化函数声明分组，仅当组内恰有一条漏洞+一条修复记录时登记为配对（本次建库：7,578 条记录、7,574 唯一 idx、3,446 确认配对）。
- **排重**：`HistoricalRetriever(index, exclude_commit=修复提交SHA)` 在排序取前若干条前排除同提交历史记录；服务端对批量/快照准备自动记录来源并排除。
- **可选 BGE+BM25**：`FVA_RAG_BACKEND=bge` 使用本地 `bge-small-en-v1.5` 模型；正文 400 token 分块（重叠 32），向量召回默认 20 条，候选内 BM25 重排（k1=1.2、b=0.75；C/C++ 标识符完整，中文按单字/双字切分）。启动时校验索引与版本，索引不热更新；每检索器 1 运行 + 4 等待异步任务。
- **条件提取与复核**：`prepare` 默认保留空条件；`--annotations` 导入人工复核标注（`field` 仅 `func/cve_desc/commit_message`，安全条件仅 `func/commit_message`，逐字原文校验，每类最多 6 条）；未经复核的模型候选不入库；历史条件只是线索。
- **效果记录（`docs/evaluation.md`）**：BGE+BM25 全量 300 条完成，P-C 47 / P-V 38 / P-B 57 / P-R 8；50 对检索消融中 FTS5 26 对完整 P-C 7、Word2Vec 28 对 P-C 11、BGE+BM25 26 对 P-C 11；即检索改动并未在该条件下超过 FTS5 baseline，故默认保留 FTS5。

### 4.4 任务 API / SSE / 持久化 `api/service.py`

- 任务与样本状态、事件、报告、失败、测量存于 SQLite；状态变更与事件序号同事务提交；`/reports` 返回截至某 `seq` 的一致快照（`reports`、`active_samples`、`failed_samples`、`failures`、`progress`）。
- SSE `/events` 支持 `after_seq`（优先）与 `Last-Event-ID`，先重放再推送；前端先读 `/reports` 的 `seq` 再订阅。共 9 类事件。
- 重启时把 `queued/running` 任务标为失败并保留已完成报告与部分分析；`result.jsonl` 只对全部成功且唯一任务放行，否则 409；失败样本不补 0。
- 测量逐样本记录 mode、`RunConfig`、模型/工具调用、输入/输出 token（缺失为 `null`）、耗时与状态。
- `/api/tasks/{id}/discussion`：基于已完成报告问答（`history` 最多 12 条消息、问题最长 8000 字符；503 `discussion_unavailable`、404 `report_missing`）。
- `/api/reviews`：供 Bot 批量提交同一提交上已定位的函数，固定 `conditions` 模式。

### 4.5 导出与评测 `evaluation/`

- `CourseExporter`：校验 idx 为整数/字符串、一一对应且唯一，按输入顺序输出 `{"idx":..., "prediction":...}` 每行一条，保持原类型；不输出理由/模式/证据。
- 课程评分：`python -m app.evaluation --evaluator <evaluation.py> --dataset <test.jsonl> --result <result.jsonl>` 通过 `runpy` 调教师脚本（不改写评分逻辑），要求最终评分 300 唯一 ID、150 完整对，输出 P-C 等与等级。
- 等级：A ≥ 30、B 25–29、C 20–24、D < 20（按 P-C）；`P-R > P-C/2`（严格大于）降一级，最低 D。
- `compare.py` 按课程原始相邻顺序比较两套结果；`function_only.py` 提供可断点续跑的函数基线批跑（每样本检查点、失败尝试记录）。

### 4.6 Web 界面 `frontend/`

- React 18 + TypeScript + Vite 单页应用：
  - 输入：`ModeSelect` 三模式；`SingleInputForm`（函数、修复提交 URL、显式该提交/父提交，先 `/api/snapshots` 后 `/api/detections`）；`BatchUploadForm`（JSONL 上传）。
  - 任务/实时：`useTaskStream` 先读 `/reports` 再以 `seq` 作 `after_seq` 订阅 SSE，只应用更大 seq 的事件，迟到旧快照不覆盖；按 `(type, value)` 的 `idx` 键区分整数 `1` 与字符串 `"1"`；失败保留已有分析；终态补读快照。
  - 报告：按假设分组的条件三态标签、证据位置（代码 `path:start-end` / 历史 `case_id`）、`trace` 列表、`token` 统计、阶段剖面、`TokenGauge`、`TelemetryDrawer`。
  - 报告问答：`useReportChat`（对话保存在当前浏览器标签页会话存储，按任务与样本隔离）。
  - 支持 `?task=<task_id>` 深链。
- 质量：13 个测试文件 / 92 个用例；`tsc --noEmit`、`vite build` 通过。

### 4.7 GitHub Bot `bot/`

- 独立 FastAPI 服务（`app.bot.service:build_app`，默认 8001），通过 HTTP 调用检测服务。
- GitHub App 客户端用 `openssl` 签 RS256 JWT 换 installation token；`/github` webhook 先对原始 body 做 HMAC-SHA256 验签，`authorized()` 校验事件、安装、仓库、评论者与 `author_role`（`OWNER/MEMBER/COLLABORATOR`）；`X-GitHub-Delivery` 幂等入 SQLite 队列。
- 触发：`@<app-slug> review`（审查 PR head 改动函数）、行内评论 `@<app-slug> 问题` 追问；也支持 `artifacts/bot/<PR>-<head>.json` 手动绑定报告。
- 改动函数识别：分页读 PR 文件，仅 C/C++ 扩展名且非删除文件；读取 head blob 源码，用 **tree-sitter** 解析 `function_definition`，结合 patch 增删行定位被改动函数；调用 `/api/reviews` 提交 `conditions` 任务；轮询后对 PR 右侧可评论行发评论/汇总，并写 `reviews`/`threads`/`turns` 表；PR diff 只用于定位，不进模型上下文。
- 评论用 marker 防重复；`FVA_WEB_URL` 为回环时省略报告链接。

### 4.8 报告问答 `api/discussion.py`

- 模型读取已完成报告 JSON 回答关于证据位置、修复建议与结论局限；支持多轮历史（最近 6 轮/12 条消息）。`FVA_CHAT_MODEL` 可指定问答模型（默认跟随 `FVA_MODEL` 或 `deepseek-v4-flash`）；MiMo 系列自动关闭思考模式。

---

## 5. 全量消融实验

### 5.1 目标与设计

回答两个问题：

1. **Q1**：在函数本身之外加入**历史漏洞检索**与**自主仓库读取**，能带来多少提升？（`function_only → rag_context`）
2. **Q2**：再加入**历史条件提取、漏洞条件追踪与反证检查**，还能带来多少提升？（`rag_context → conditions`）

### 5.2 数据、配置与口径

| 项 | 取值 |
| --- | --- |
| 数据集 | 课程 `test.jsonl`：150 对（300 条），SHA-256 `468950573987fab70cd97edd8b48b08b6b2163520c1746038b816cbd34f8f843` |
| 运行基线 | `main @ 05020ea` + 未提交的本地实验改动（网关、配额与路径容错，见 5.6）；不能用本 PR 的干净基线直接复现 |
| 历史库 | `knowledge.jsonl`（SHA-256 `1b2853c09ac10b5b60d8e995cbf4461b65414dcf90e0cc5086b788caeae1aaaa`）；FTS5 建库 7,578 条、3,446 确认配对 |
| 模型 | `deepseek-v4.1-flash`（目录标注 V4.1-Flash-1214），思考强度 high；`temperature=0` 照配（思考模式下不生效） |
| 提示词 | 本轮 `function_only`、`rag_context` 使用各自的模式专用提示词（不随 `prompt_version` 变化）；只有复用的 `conditions` 组使用 `conditions-v3` |
| 预算 | 本轮两组：模型 28 次 / 工具 32 次 / 单样本 900 秒；请求 `max_output_tokens=2048`（实际 usage 超出，见 5.6）；`rag_context` 并发 2，`function_only` 并发 8 |
| 选版 | `target=1` 父提交版本，`target=0` 修复提交版本 |
| 提交入口 | `POST /api/batches`（function_only 用 `app.evaluation.function_only` ；rag_context 用 batches） |
| 复用 | `conditions` 行取自 `docs/evaluation.md`（DeepSeek high 原版全量：`conditions-v3`、FTS5、28/32、基准 300 秒且其中 1 条延长到 600 秒、并发 2）；本轮未重跑 |


### 5.3 最终结果

| 实验 | P-C | P-V | P-B | P-R | 误报 | 漏报 | 等级 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `function_only` | 25 | 88 | 30 | 7 | 95 | 37 | **B** |
| `rag_context` | 48 | 63 | 32 | 7 | 70 | 39 | **A** |
| `conditions` | 52 | 35 | 53 | 10 | 45 | 63 | **A** |

- 复核：课程 `evaluate()` 对 `function_only` 返回 `(300, 300, {'P-C':25,'P-V':88,'P-B':30,'P-R':7})`，对 `rag_context` 返回 `(300, 300, {'P-C':48,'P-V':63,'P-B':32,'P-R':7})`；两组均 300/300 完成、无缺失。
- 等级：`function_only` P-C 25 → B（P-R 7 ≤ 12.5）；`rag_context` P-C 48 → A（P-R 7 ≤ 24）；`conditions` 52 → A。

### 5.4 Q1：function_only → rag_context 的逐对转移（150 对）

| function_only \ rag_context | P-C | P-V | P-B | P-R |
| --- | ---: | ---: | ---: | ---: |
| P-C (25) | 13 | 7 | 5 | 0 |
| P-V (88) | 21 | 50 | 11 | 6 |
| P-B (30) | 12 | 4 | 13 | 1 |
| P-R (7) | 2 | 2 | 3 | 0 |

- P-C：25 → 48，**+23 对**（16.7% → 32.0%）；P-V：88 → 63（-25）；P-B：30 → 32（+2）；P-R：7 → 7（0）。
- 误报 95 → 70（-25），漏报 37 → 39（+2）。
- 逐对看，原 P-V（两版都报漏洞）的 88 对中有 21 对变成 P-C，是增益主要来源；原 P-B 的 30 对中有 12 对变为 P-C，另有 1 对变为 P-R（判反）；原 P-C 的 25 对中有 13 对保持 P-C，7 对退化为 P-V、5 对退化为 P-B。

**典型改善与退化案例**（均来自本轮 `function_only → rag_context` 对照）：

- **改善（P-V → P-C）**：课程 `test.jsonl` 第 29 对、`idx=195230`（target=1）与 `idx=222737`（target=0），函数 `pjmedia_rtcp_xr_rx_rtcp_xr`。`function_only` 预测 1/1，`rag_context` 预测 1/0。
  - `function_only` 对修复版仍判 1，理由是只看函数时看到 `rtcp_xr->common.pt` 在 `size` 校验前被读取，且无法从调用方确认公共头长度有保证。
  - `rag_context` 对修复版改判 0：其 `reason` 按 `pjmedia/include/pjmedia/rtcp_xr.h` 的 packed 结构体尺寸、逐块 `sizeof` 检查及 `pjmedia/src/pjmedia/rtcp.c` 的调用方长度约束，说明这些读取都在缓冲区边界内；漏洞版两组都判 1。
  - 复核：在 `G2-accumulated-reports.json` 取 `idx=222737`，核对 `evidence` 中的 `pjmedia/src/pjmedia/rtcp_xr.c:409-639`、`pjmedia/include/pjmedia/rtcp_xr.h` 与 `pjmedia/src/pjmedia/rtcp.c` 条目；再对照 `G1-function_only/222737.json` 的 `reason` 与其 `prediction=1`。
- **退化（P-C → P-B）**：课程 `test.jsonl` 第 103 对、`idx=196894`（target=1）与 `idx=247755`（target=0），函数 `InvertibleRWFunction::CalculateInverse`。`function_only` 预测 1/0，`rag_context` 预测 0/0（漏洞版由正确变为漏报）。
  - `function_only` 对漏洞版判 1，理由指出盲化因子未约束 Jacobi 符号、两个平方根类可能泄露素因子；对修复版判 0，理由已识别该函数包含 CVE-2015-2141 的修复。
  - `rag_context` 对漏洞版判 0，理由是盲化、CRT 与最终 `ApplyFunction(y) != x` 的复验足以排除问题；它仍对修复版判 0，没有把版本差异反映到漏洞版的判定上。
  - 复核：在 `G2-accumulated-reports.json` 分别取 `idx=196894` 与 `idx=247755`，核对 `reason` 与 `evidence` 中的 `rw.cpp:124-158/164`、`config.h` 版本引用；再对照 `G1-function_only/196894.json` 与 `G1-function_only/247755.json` 的 `reason` 和 `prediction`。

复核时按课程 `evaluation.py` 的相邻两条记录规则配对，`target=1` 为漏洞版、`target=0` 为修复版；预测从 `G1-function_only/result.jsonl`、`G2-rag_context/result.jsonl` 读取，测量值来自对应样本的 `measurement`。上述理由与证据位置是对留存报告的摘录，不是重新运行模型或人工重审代码后的新结论；两个案例只用于说明模型行为为何随上下文变化，总体效应仍以 150 对计数为准。

### 5.5 Q2：rag_context → conditions

按表格数字：P-C 48 → 52（**+4 对**，32.0% → 34.7%）；P-V 63 → 35（-28）；P-B 32 → 53（+21）；P-R 7 → 10（+3）；误报 70 → 45（-25）；漏报 39 → 63（+24）。

- 解读：`conditions` 组误报更少（P-V 大幅下降），但把更多对判为"两版都无漏洞"（P-B 上升），因此 P-C 仅小幅上升，漏报增加。
- 由于 `conditions` 的逐样本预测未随文档一并提供（且口径不同），未做逐对转移统计；该比较只能作为按文件数字的参考。

### 5.6 执行情况与成本

下表只统计每条样本**最终成功**那次 `measurement`；失败/中断的尝试另列在后文，不计入前三行。

| 组 | 完成 | 模型调用 | 工具调用 | 输入 tokens | 输出 tokens | 样本耗时之和 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `function_only` | 300/300 | 300 | 0 | 688,134 | 2,849,882 | 22,830.7 s |
| `rag_context` | 300/300 | 6,885 | 6,556 | 103,551,645 | 9,665,235 | 132,579.1 s |

- `function_only`：并发 8，墙钟约 50 分钟；无失败尝试。
- `rag_context`：并发 2；因 WorkBuddy 额度耗尽、快照存储配额、跨平台大小写路径冲突等分多轮续跑（run1–run9），从 run1 启动到 run9 完成累计墙钟约 36 小时；300 条成功测量中 292 条含 token 数值，其余 8 条为 `null`（未记录，不按 0 计）。
- 成本口径：token 为 WorkBuddy 网关 usage 返回的输入/输出，包含重复发送的上下文；样本耗时之和受并发、快照准备与网关等待影响，不能当作墙钟时间。`max_output_tokens=2048` 只是请求参数：`function_only` 每条样本只调用一次模型，300 条中有 228 条 `output_tokens>2048`，最大为 50,227（`idx=195691`）。这说明网关返回的 completion token 实际不受该请求值硬限制，或计入了推理输出；留存记录没有回显两者，只能确认 2048 不是有效的总量上限，不能拿它解释 token 总量。

**失败与重试（单独统计）**。`artifacts/ablation_full/tasks.sqlite3` 中 9 个续跑任务共有 1,342 条输入记录：300 条最终成功（300 个不同 idx）、1,042 条失败尝试。失败错误码：`interrupted` 894、`snapshot_export_failed` 42、`model_failed` 33、`timeout` 16、`function_not_found` 16、`function_scan_limit` 16、`storage_quota_exceeded` 10、`repository_fetch_failed` 10、`snapshot_too_large` 4、`repository_fetch_timeout` 1。

| `rag_context` 尝试 | 记录数 | 模型调用 | 工具调用 | 输入 tokens | 输出 tokens | 样本耗时之和 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 最终成功 | 300 | 6,885 | 6,556 | 103,551,645（292 条） | 9,665,235（292 条） | 132,579.1 s |
| 失败尝试 | 1,042 | 566（1,034 条） | 536（1,034 条） | 未留存（0/1,042 条） | 未留存（0/1,042 条） | 34,323.2 s（1,034 条） |
| 已有记录合计 | 1,342 | 7,451（1,334 条） | 7,092（1,334 条） | 103,551,645（292 条） | 9,665,235（292 条） | 166,902.4 s（1,334 条） |

- 失败尝试的输入/输出 token 字段全部缺失，不能按 0 计；另有 8 条失败尝试的调用数与耗时也是 `null`。表中括号是该列有值的记录数，合计只用已有记录相加，因此不是完整成本。失败尝试没有成功补成任何预测。

**本轮依赖的本地实验改动（未提交，也不在本 PR 内）**。下列环境变量在 `main @ 05020ea` 中均未被读取，只在实验时对 6 个 backend 文件的未提交改动里生效：

- `backend/app/agent/runner.py`：接入 OpenAI 兼容桥接的 `FVA_MODEL_BASE_URL`、`FVA_MODEL_API_KEY`（并开启流式），用 `FVA_REASONING_EFFORT=high` 设置 `reasoning_effort`。
- `backend/app/main.py`：读取 `FVA_STORAGE_MAX_BYTES=80 GiB`、`FVA_STORAGE_MAX_ENTRIES=50M`、`FVA_MAX_SNAPSHOT_BYTES=4 GiB`、`FVA_MAX_FILE_BYTES=16 MiB`、`FVA_ALLOW_COURSE_EXTRACTOR_OMISSIONS=1`、`FVA_SKIP_CONFLICTING_PATHS=1`、`FVA_SKIP_NON_CODE_INVALID_PATHS=1`，并构造带对应参数的 Git 客户端和仓库适配器。
- `backend/app/repository/adapters.py`、`gitclient.py`、`locate.py`、`tools.py`：把全局条目上限传入快照存储，新增大小写冲突路径跳过参数，并把定位扫描字节上限传入函数定位。`FVA_STORAGE_DIR` 是 `main` 已支持的变量，不属于这些新增项。

因此，在干净 `main` 上设置上述变量不会生效，按其默认配额运行大仓库会触及原有上限并失败；要复现本轮全量需要另行实现同等本地改动，或在包含这些能力的版本上重跑。这些改动不修改提示词、工具 API 或评分规则，但跳过冲突/非法路径**会改变物化快照包含的文件集合**（可能少少量文件），不能把本轮描述为对默认行为的零干预对照。历史镜像另经 GitHub 代理预填充（直连过慢）后由仓库模块离线物化，期间还切换了 WorkBuddy 账号池中的账号继续运行。

---

## 6. 测试与质量保证

### 6.1 自动化测试

| 范围 | 数量 | 说明 |
| --- | --- | --- |
| 后端 | 244 个测试函数 / 参数化后 **592** 用例 | `pytest -q` 约 28 秒全通过 |
| 前端 | **13** 个文件 / **92** 用例 | `vitest run` 全通过 |
| 规范 | `ruff check` 通过；`ruff format --check` 132 文件已格式化 | — |
| 类型/构建 | `tsc --noEmit` 通过；`vite build` 通过 | — |

后端测试覆盖：Agent 内核（工具 schema、条件支持/反证/未知、模式隔离、伪造证据拒绝、预算与超时、会话隔离、提示词注入）；API（三模式、批量类型隔离与部分失败、重启恢复、SSE 续接、测量、批量上限）；仓库模块（选版、URL/私网/DNS、函数定位边界、路径穿越、符号分类、取消语义、真实本地 git 安全参数与导出）；RAG（去重排除、重排、版本匹配、损坏索引、并发、条件复核）；评测与导出；Bot（命令、渲染与流程）。

### 6.2 CI 与联调

- `.github/workflows/backend.yml`：Python 3.11、`uv sync --locked`、`ruff check`、`ruff format --check`、`uv run --with "numpy>=1.26,<3" pytest -q`（向量测试用确定性假编码器，无需模型或 API 凭据）。
- `app.demo` 合成联调：上传 `examples/synthetic.jsonl`（`mode=conditions`）3/3 完成，`idx=1`/`"1"`/`"unknown"` 判定 1/0/0，条件 supported/refuted/unknown，82 条事件。
- 真实仓库 smoke test：`tiny-AES-c` 提交快照定位 `aes.c:219-222`、`memcpy` 6 处、`AES_init_ctx` 6 处，二次准备 0.1 秒命中缓存。

---

## 7. 部署与使用

### 7.1 演示入口（无需密钥与课程数据）

```sh
uv sync --locked
uv run uvicorn app.demo:build_app --factory --app-dir backend --host 127.0.0.1 --port 8000
# 前端
cd frontend && npm install && npm run dev   # http://127.0.0.1:5173，/api 代理到 8000
```

打开 `http://127.0.0.1:8000/docs`；上传 `examples/synthetic.jsonl` 测试批量流程。演示使用脚本模型与合成材料，不代表真实效果。

### 7.2 正式入口（FTS5 默认）

```sh
export PYTHONPATH=backend
export DATA=data/dataset                # 课程下发的 test.jsonl、knowledge.jsonl、evaluation.py
python -m app.rag.catalog build "$DATA/knowledge.jsonl" storage/history.sqlite3
export DEEPSEEK_API_KEY=...            # 或 OPENAI_API_KEY + OPENAI_BASE_URL
export FVA_MODEL=deepseek-v4.1-flash
export FVA_PROMPT_VERSION=conditions-v3  # 只影响 conditions 模式；另两种模式用各自固定的专用提示词
export FVA_RAG_BACKEND=fts5
export FVA_HISTORY_INDEX=storage/history.sqlite3
uv run uvicorn app.main:build_app --factory --app-dir backend --host 127.0.0.1 --port 8000
```

批量检测与导出：

```sh
DATA=data/dataset
curl -F "file=@$DATA/test.jsonl" -F "mode=conditions" http://127.0.0.1:8000/api/batches
curl -o artifacts/result.jsonl http://127.0.0.1:8000/api/tasks/{id}/result.jsonl
PYTHONPATH=backend python -m app.evaluation --evaluator "$DATA/evaluation.py" --dataset "$DATA/test.jsonl" --result artifacts/result.jsonl
```

> FTS5 默认后端下，必须通过 `/api/snapshots`、`/api/batches`、`/api/reviews` 提交，让服务端记录修复提交以在检索中排除；直接提交裸 `snapshot_ref` 时检索返回依赖错误。

> 以上命令使用课程约定的 `data/dataset/` 目录，演示干净 `main` 的默认入口。5.6 的全量实验用的是放在 `data/` 下的本地副本，并依赖未提交的本地改动及 `FVA_TIMEOUT_SECONDS=900` 等参数；直接按上述默认入口运行时大仓库可能触及默认配额，不能直接复现全量结果。


## 8. 局限性与改进方向

1. **口径差异**：本轮 `function_only`/`rag_context` 走 WorkBuddy 渠道（标注 1214）、用各自的模式专用提示词并限时 900 秒；`conditions` 行为 `docs/evaluation.md` 的原官方渠道记录（`conditions-v3`、基准 300 秒且其中 1 条延长到 600 秒）；三行不是严格同配置对照。此外 WorkBuddy 返回的输出 token 实测超过请求的 `max_output_tokens=2048`，实际生效上限未确认，不能把 2048 当成有效输出预算。若要严谨归因 Q2，应在同一模型/渠道/提示词/预算下重跑三组（或统一口径）。
2. **单用户、无鉴权**：当前仅支持本地单用户、单 Uvicorn worker；任务 ID 不是访问凭证；进程内锁不适用多进程部署；公开部署前需补认证与授权。
3. **快照存储治理**：默认配额（单快照 256 MiB/2 GiB 总量/20 万条目）不足以容纳 150 对全量大仓库；本次靠未提交的本地实验改动调大后完成（见 5.6，本 PR 不含该改动），但已发布快照不自动回收，长期需引用计数/到期释放。
4. **跨平台路径冲突**：Linux 等仓库有仅大小写不同的路径（如 `xt_RATEEST.h`/`xt_rateest.h`）；Windows 下默认导出失败。本次用未提交的“跳过冲突项”导出开关绕过，可能少导出少量文件并改变快照内容（见 5.6）；根本做法是在大小写敏感文件系统（或 Linux 部署）上导出。
5. **文本级定位**：`locate_function`/`find_symbol` 为文本/词法启发式，无宏展开、条件编译与完整 AST；Bot 的改动函数识别用 tree-sitter 是补充。大文件（>2 MiB 默认）可能被跳过导致 `function_scan_limit`（本次放宽到 16 MiB 后缓解）。
6. **模型渠道**：WorkBuddy 兼容桥接非官方接口，存在上游限流、账号额度耗尽与封控风险；本次发生多次额度中断与续跑；正式实验宜用官方 DeepSeek API 或稳定渠道。
7. **结果解读**：`rag_context → conditions` 的 P-C 只小幅提升且漏报增加；`conditions` 的逐样本预测未提供，未做转移分析。单次全量实验也应留意随机性。
8. **工程化缺口**：前端无 CI；`npm run build` 不做类型检查；`docs/` 个别旧句（如 `docs/method.md`“待验证”）未同步更新。

改进方向：补充同一渠道三组全量对照与重复实验；鉴权与多用户；快照引用计数回收；在 Linux 上导出快照；扩展条件追踪的召回与证据复核；把本次实验产物（`artifacts/ablation_full/`）归档到课程提交包（`.git` 忽略）。

---

## 9. 团队分工

| 成员 | 主要职责 |
| --- | --- |
| 陈子星（组长，`Ars1027`） | 接口与共享契约、条件驱动 Agent、检测 API 与 SSE、集成验收、Bot 验收 |
| 安晟毅（`an03030112`） | 历史案例整理、成立条件与安全条件提取、RAG |
| 臧天心（`Z-TianX`） | 指定版本快照、代码上下文与证据定位工具 |
| 周德铭（`784106968`） | Web 界面：输入、实时过程展示、条件证据报告 |
| 史鹏飞（`handsomeboyme`） | 课程评测、实验对照、导出、GitHub Bot 实现 |

项目按 4 个里程碑推进：M1 接口与数据准备、M2 单函数检测闭环、M3 批量评测、M4 GitHub Bot。主要 PR：#9、#10、#12、#13（#3/#4）、#17（RAG）、#18（conditions-v3 集成）、#21（Bot）、#22（实时遥测）、#23（评测文档）。

---

## 10. 总结

本项目在课程要求（历史 RAG、按需仓库读取、单版本隔离、自主 Agent、图形化界面、两字段导出与课程评分）之上，实现了**条件驱动的证据补全与反证检查**：每个假设拆成可核实条件，条件状态（支持/反证/待确认）与证据 ID 可追溯，并做了可对照的模式开关与完整实验记录。

本次 150 对全量结果：`function_only` 25/88/30/7（B）、`rag_context` 48/63/32/7（A）、`conditions`（复用）52/35/53/10（A）。最直接的结论是：**引入历史检索与自主仓库读取使 P-C 提升 23 对、误报下降 25 对**；而按文件数字，再加条件补全/反证检查仅把 P-C 从 48 提到 52，同时漏报上升——说明"条件机制"的效果高度依赖证据是否覆盖真实漏洞路径，仍需在同口径下进一步验证与调优。
