# 四人试运行手册

English: [Four-person pilot guide](../en/pilot-guide.md) | 简体中文

## 试运行前

1. 执行 `uv sync`，并运行 [README](../../README.zh-CN.md) 中的验证命令。
2. 使用 fixture 模式进行确定性演练；或者仅在当前 shell 中设置 `PRIVATE_COUNCIL_MODEL_API_KEY` 后运行 `scripts/setup_profiles.sh`。
3. 启动四个项目范围内的网关并确认状态。不要停止或重新配置无关的全局 Hermes Profile。
4. 打开应用，创建默认的 2026-10-01 至 2026-10-07 深圳出发房间。

## 参与者步骤

1. 只将每个人自己的邀请 Token 发送给对应的人。
2. 每个人打开参与者入口，编辑自己的结构化 Preference Contract，并确认它。
3. 参与者可以使用私有聊天澄清自己的需求；组织者无法读取这段聊天。
4. 第一批评估完成后，每位参与者复核自己的 Agent `reject` 决定。确认拒绝后它才生效；未确认则保持无效。

## 组织者步骤

1. 等待四份 Contract 全部确认。
2. 启动第一轮。应用将所有候选各发送一次到四个固定端点。
3. 对处于 `awaiting_manual_evaluation` 的参与者，通过该参与者认证的手工端点提交严格的 version-1 Envelope 进行处理。
4. 查看公开结果。如果没有可行候选，添加或调整候选一次，然后启动第二轮。
5. 永远不要把缺失/无效的 Agent 输出解释为接受，也不要启动第三轮。

## 完成和失败状态

- `results_ready`：每个 Agent 响应都有效，并且所有生效的拒绝都完成了所有者复核。
- `agreed`：四位参与者都明确接受同一个可行候选。
- `awaiting_manual_evaluation`：某位参与者必须提供或修正自己完整的 Envelope。
- `awaiting_round2`：第一轮没有可行候选，并且还允许进行一次调整。
- `deadlocked`：两轮完整评估后仍没有所有参与者都能接受的候选。应用保持决策未解决。

试运行结束后可以保存组织者审计导出和最终公开结果，但不要导出参与者 Contract、原始聊天、私有数值或原始 Agent 响应。
