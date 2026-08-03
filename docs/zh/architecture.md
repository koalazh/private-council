# 架构

English: [Architecture](../en/architecture.md) | 简体中文

## 运行时边界

```text
浏览器
  │ 签名 HttpOnly UI 会话 / 参与者或组织者操作
  ▼
Private Council FastAPI BFF + Decision Core
  │ 固定白名单 URL + 每个 Profile 独立的 Bearer Token
  ├──► Hermes API Server: participant-a
  ├──► Hermes API Server: participant-b
  ├──► Hermes API Server: participant-c
  └──► Hermes API Server: participant-d
          │ 每个端点各自对应一个私有 Hermes Profile
          ▼
      上游模型提供商
```

浏览器不会选择 Profile、端点或上游模型凭据。服务端根据创建房间时生成、并在认证后取得的不透明参与者 ID 推导绑定关系。

## 责任归属

| 关注点 | 负责方 |
| --- | --- |
| 私有 Contract 的存储和编辑 | 参与者认证的应用端点 + SQLite |
| 私有候选解释 | 该参与者的 Hermes Profile |
| Envelope Schema 和完整批次校验 | Pydantic 模型 + BFF |
| 可行性和已确认拒绝语义 | Decision Core |
| Pareto 支配和三个视图 | Decision Core |
| 安全的聚合冲突标签 | Decision Core + 披露策略 |
| 房间状态和两轮限制 | service/database |
| 所有者复核和最终同意 | 已认证的参与者端点 |
| 删除和审计记录 | 组织者端点 + database |

应用不会要求参与者 Agent 为房间排序、与其他 Agent 协商、放宽硬约束或发布最终同意。

## 评估流程

1. 四位参与者分别编辑并明确确认自己的 Preference Contract。
2. 组织者启动一轮评估。BFF 将完整候选批次和仅属于该参与者的 Contract，并发发送到每个固定端点。
3. 每个响应都必须是 version-1 Envelope，且每个候选恰好出现一次，不得包含额外字段。格式错误的响应只进行一次固定的纠正重试；仍失败则将该参与者置为 `awaiting_manual_evaluation`。
4. Agent 的 `reject` 在所属参与者确认前不生效。原始 Envelope 只留在对应参与者的私有视图中。
5. Decision Core 只过滤已确认的拒绝，计算 Pareto 支配，然后生成 Protect the Floor、Balance the Burden 和 Maximize Acceptance 三个视图。
6. 如果没有候选保留，组织者可以添加或调整候选一次，并运行第二次完整批量评估。第三轮会被拒绝。
7. 房间进入 `agreed` 前，所有参与者都必须用 `accept` 或 `accept_with_public_condition` 明确选择同一个可行候选。

## 持久化

SQLite 在房间范围内保存私有 Contract、各轮 Envelope、所有者复核决定和同意记录。Token 只以哈希形式保存。公开投影不包含 Contract、私有数值、原始聊天、参与者 ID 或原始 Agent 文本。
