# 史鹏飞：评测与 GitHub Bot

你是史鹏飞的编码 Agent，本轮处理 #7。Bot 实现已通过 #21 合并，#8 交由陈子星验收。阅读 AGENTS.md、issue、docs/interfaces.md、docs/method.md 和已有实现。

## #7 评测

在 backend/app/evaluation 中消费检测 API 的报告，导出仅含 idx/prediction 的 JSONL，并核对课程配对与评分规则。检查完整性、重复标识、失败项和降级阈值。

按 #7 和 docs/method.md 复核已有 DeepSeek 思考强度、MiMo 单函数基线和 DeepSeek 小样本实验。按实际模式和预算分列指标、成本、失败与典型案例，注明共同配对范围和复核步骤。无需补跑三种模式。

## #8 Bot

M3 验收后，通过 GitHub PR 评论触发 `backend/app/bot`，审查 PR head 中有改动的 C/C++ 函数。复用准备层与检测 API，在 GitHub 回复判定和关键条件证据。配置公开报告前端时附上报告入口。模型仅接收指定版本的函数及上下文。

陈子星结合 #19、#20 的实机记录完成验收。

交付 #7 的 PR，说明复核方式、验证结果和剩余依赖。
