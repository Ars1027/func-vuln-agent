# GitHub App 报告回复

GitHub App 订阅 Issue comment 和 Pull request review comment，申请 Contents 只读和 Pull requests 读写权限，并安装到演示仓库。将 HTTPS webhook 转发到本服务的 `/github`。API 和 Bot 共用后端主机。

Bot 进程需要下列环境变量：

- `FVA_BOT_REPO` 为安装的仓库全名。
- `GITHUB_APP_ID`、`GITHUB_APP_SLUG`、`GITHUB_INSTALLATION_ID` 标识 App 和安装。
- `GITHUB_APP_PRIVATE_KEY_PATH` 指向只允许服务账号读取的 PEM 文件。主机需安装 OpenSSL。
- `GITHUB_WEBHOOK_SECRET` 与 App 设置一致。
- `DEEPSEEK_API_KEY` 用于解释报告。`FVA_WEB_URL` 可设置为 PR 读者能访问的报告前端地址。
- `FVA_API_URL` 默认为 http://127.0.0.1:8000。

从项目根目录运行：

```shell
uv run --frozen uvicorn app.bot.service:build_app --factory --app-dir backend --host 127.0.0.1 --port 8001
```

在 PR 主讨论区提交 `@应用标识 review` 后，Bot 按 PR head 的变更行定位 C/C++ 函数定义，向检测 API 提交 conditions 任务，并将成功报告或失败原因回写到 PR。行内追问沿用该提交的报告。PR diff 仅用于定位变更行。

PR 汇总显示审查覆盖、潜在问题和未完成项，并链接到对应的行内发现。行内评论先给结论，可展开查看中文审查依据和原提交的代码证据。报告前端为回环地址时，评论省略报告入口。

已有报告也可手动绑定。核实任务、
样本、提交、路径和行号，在 `artifacts/bot/<PR编号>-<完整head SHA>.json` 中写入：

```json
{"task":"替换成后端任务ID","idx":"copy_prefix","path":"examples/review_fixture.cpp","line":5}
```

行号需在本次改动右侧可评论的位置。省略 path、line 可发布普通 PR 评论。仓库所有者、成员和协作者可以在 PR 评论区输入 `@应用标识 review`，也可以在 Bot 的行内评论线程用 `@应用标识 问题` 追问。绑定到旧提交的线程使用原报告。任务链接使用 `?task=<任务ID>`。浏览器和 GitHub 对话分别保存。

投递先验签，再写入本地 SQLite 队列。服务重启后继续处理待执行投递，失败类型保存在 jobs 表，GitHub 重发同一 delivery 可重试。停止 webhook 服务并停用 App 安装即可停止处理。
