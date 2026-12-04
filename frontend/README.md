# frontend：检测界面（#6）

React + TypeScript 单页应用，负责单样本/批量输入、实时过程展示，以及按漏洞假设组织的条件证据报告。
字段与行为以 [`docs/interfaces.md`](../docs/interfaces.md) 为准，模块归属见 [`docs/team.md`](../docs/team.md)（Web：周德铭）。

## 运行

需要 Node.js 22.22+（与 `package.json` 的 `engines` 一致）：测试环境使用的 `jsdom@30` 要求
`^22.22.2 || ^24.15.0 || >=26`，用 Node 18/20 安装会得到不受支持的测试环境。先启动后端，再启动前端。

```sh
# 1. 仓库根目录：启动离线演示后端（合成材料 + 脚本模型，无需密钥）
uv run uvicorn app.demo:build_app --factory --app-dir backend --host 127.0.0.1 --port 8000

# 2. frontend 目录
npm install
npm run dev            # http://127.0.0.1:5173
```

开发服务器把 `/api` 代理到 `http://127.0.0.1:8000`，浏览器只发出同源请求，因此**后端不需要开放 CORS**。
后端地址可用 `VITE_PROXY_TARGET` 覆盖：复制 `.env.example` 为 `.env` 后修改该值并重启开发服务器。
配置按 Vite 当前模式读取 `.env` / `.env.[mode]`，Shell 环境变量优先；变量说明见 [`.env.example`](.env.example)。

正式构建与本模块自检：

```sh
npm run typecheck      # tsc --noEmit
npm run test           # vitest run
npm run build          # 产物在 frontend/dist/
```

## 与后端的对应关系

| 界面动作 | 接口 |
| --- | --- |
| 准备快照并开始单条检测 | `POST /api/snapshots` → `POST /api/detections` |
| 上传课程 JSONL 批量检测 | `POST /api/batches`（multipart：`file`、`mode`） |
| 任务状态、完成计数、失败项 | `GET /api/tasks/{task_id}` |
| 报告快照（含运行中与失败样本） | `GET /api/tasks/{task_id}/reports` |
| 实时过程事件 | `GET /api/tasks/{task_id}/events?after_seq={seq}`（SSE） |
| 实验配置与运行测量 | `GET /api/tasks/{task_id}/measurements`（按需展开读取） |
| 下载课程结果 | `GET /api/tasks/{task_id}/result.jsonl` |

`mode`（`function_only` / `rag_context` / `conditions`）由界面选择，作为运行配置提交，不进入样本内容。

## 状态更新规则

- **先快照后事件**：进入任务或点“刷新快照并续接”时，先读 `/reports`，再以该响应的 `seq` 作为
  `after_seq` 订阅事件；进行中的分析因此可以恢复。
- **只前进**：只应用比本地已应用序号更大的事件；迟到且 `seq` 更小的报告快照不覆盖当前状态。
- **按位置定位**：事件先按 `task_id` 过滤，再按样本原始类型的 `idx` 定位样本，最后在各自列表内按 `id` 合并。
  整数 `1` 与字符串 `"1"` 使用不同的键（`src/state/idx.ts`），不会互相覆盖。
- **失败保留**：`error` 事件把对应样本移入失败状态，但保留已到达的分析；执行失败不会被补成 `prediction=0`。
  快照里只有 `failures`、没有对应样本状态的失败项（服务重启中断排队输入）也会补成失败态，不漏项、不少计。
- **标识无损**：整数 `idx` 超出 JavaScript 安全整数范围（±2^53-1）时，HTTP 响应报
  `idx_not_representable`，SSE 事件跳过并显示提示（包括事件内嵌报告的 `idx`）；
  不接受已被 `JSON.parse` 舍入、可能合并不同样本的标识，需要大整数请改用字符串。
- **已受理不丢**：任务提交成功后立即记下 `task_id`，随后读取快照或状态失败时仍保留该任务并可重试。
- 事件流收到 `task_completed` 后主动关闭，避免服务端结束流后被浏览器反复重连；快照之后确认任务已终止时，
  再读一次最终报告快照后关闭连接，补齐两次读取之间产生的报告与失败项，不再订阅空事件流。
- **下载只采用最新请求**：重试下载、切换任务或离开页面后，旧请求的成功与失败响应均失效；
  新任务同时清除上一任务的下载错误。

## 目录

```text
frontend/
├── README.md          # 本文件：运行与接口对应关系
├── INTEGRATION.md     # 与 app.demo 的实测联调记录
├── src/
│   ├── api/           # client.ts（HTTP）、sse.ts（事件订阅）、types.ts（共享类型）
│   ├── state/         # idx.ts（样本标识等价键）、store.ts（归约器与选择器）
│   ├── hooks/         # useTaskStream（快照 + SSE 生命周期）、useElapsed（运行计时）、
│   │                  # useChangeFlash（变化提示）、useCopyToClipboard、useFollowLatest、useTheme
│   ├── components/    # 输入工作台、证据监视器、判定报告、样本目录与任务测量
│   │   └── ui/        # 进度、耗时与条件统计组件
│   ├── lib/           # 错误处理、合成样本、C/C++ 语法高亮
│   ├── styles.css     # 表单、状态和源码展示的基础样式
│   └── console.css    # 工作台布局、主题变量和窄屏适配
└── vite.config.ts     # /api 代理与 Vitest 配置
```

## 交互与视觉约定

工作台默认使用浅色面板和深色源码屏，主题切换保存在浏览器本地。桌面从左到右依次为检测输入和样本目录、证据监视器、条件与判定。宽屏审计保留紧凑样本选择器，展开输入栏可继续编辑之前的表单。

- 监视器默认显示当前快照代码。每条证据可独立展开和收起。点击条件引用或收到新事件时，已手动展开的片段保持打开。历史案例显示来源，代码片段使用快照行号。
- 点击成立条件的证据编号可从取证记录切回源码，定位并高亮原文。片段上的「返回原判定」可回到原引用。宽度不超过 950px 时三栏按顺序排列。
- 顶栏显示任务进度、耗时和事件序号。下方任务区保留快照刷新、实验测量和 JSONL 导出，测量由用户按需获取。
- 执行失败、条件待确认和已反驳均有文字状态。失败样本保留已有证据，未返回的测量值标明缺失。

## 验证

```sh
npm run typecheck   # tsc --noEmit
npm run test        # 运行前端回归用例
npm run build       # dist/ 构建产物
```

测试覆盖样本标识类型隔离、样本内 `id` 合并、重复事件与迟到旧快照、失败保留、按假设分组等归约器行为，
并用录制自 `app.demo` 的真实事件流做契约回归；`src/app.test.tsx` 在 jsdom 中走通单条与批量界面流程；
`src/components/ui/realtime.test.tsx` 覆盖进度条分段、条件计数、计时冻结、秒数进位与变化提示；
`src/hooks/useTaskStream.test.tsx` 覆盖已受理任务在读取失败后仍可重试、终态补读、并发提交与下载乱序响应；
`src/api/client.test.ts` 与 `src/api/sse.test.ts` 覆盖 HTTP/SSE 超范围整数 `idx` 的拒绝。
连到演示后端的实测命令与结果见[联调记录](INTEGRATION.md)。

## 剩余依赖

- 真实 RAG（#2）、版本快照与仓库工具（#3/#4）接入后才能在真实仓库上联调；当前演示入口只接受
  `examples/synthetic.jsonl` 中的合成样例。
- 部署形态（`npm run build` 产物由后端或独立静态服务托管）需要在 #1 集成阶段确定；若前后端不同源，
  需由后端补齐 CORS 或由入口反向代理 `/api`。
- 当前后端只支持本机单用户、无鉴权（见 `docs/backend.md`）；界面不把任务标识当访问凭证。
