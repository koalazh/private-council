# Hermes 能力边界

English: [Hermes capability boundary](../en/hermes-capabilities.md) | 简体中文

本文记录 MVP 使用的本地 Hermes 集成，并区分源码/配置证据与应用保证；单独的 Hermes health 响应不被视为业务调用成功的证明。

## 本应用使用的本地事实

- 本地二进制：`hermes` Agent v0.19.0（2026.7.20）。
- CLI 支持独立的命名 Profile，以及每个 Profile 独立的 `HERMES_HOME` 根目录。
- Hermes API Server 暴露 `/health`、`/health/detailed`、`/v1/models`、`/v1/capabilities`、`/v1/chat/completions` 和 `/v1/responses`。
- API Server 请求使用 Bearer Token。应用调用 `/v1/chat/completions` 时设置 `stream=false`。
- API Server 可以不配置应用平台工具运行。本应用设置 `toolsets=[]` 和 `platform_toolsets.api_server=[]`；Participant Skill 是本地 Prompt/数据资产，不是启用工具的控制平面。
- Hermes 负责 Profile/Session/Memory 生命周期；应用负责房间身份、私有 Contract 权限、候选集、决策计算和同意。

## 本地实时验证记录

2026-08-03，四个项目网关均在 8651–8654 端口启动。四者都成功返回了带认证的 `/health`、`/v1/capabilities` 和 `/v1/models` 响应。Hermes 自身的运行时解析器报告四个 Profile 的有效 `api_server` 工具集均为空。由于 `/v1/toolsets` 是可用工具目录，本次没有将它作为工具启用的证明。

真实的 `/v1/chat/completions` 请求也确实到达了每个 API Server，但配置的 DeepSeek 凭据被上游以 HTTP 401 拒绝（`finish_reason=error`）。因此不宣称真实上游 Provider-backed Envelope 成功。应用保持 fail-closed：该情况会进入参与者端点错误/手工评估路径，而不会被推断为接受。

## 项目配置

`scripts/setup_profiles.sh` 会在 `.runtime/hermes` 下创建四个独立 Profile：

| Profile | API Server | 应用绑定 |
| --- | ---: | --- |
| `participant-a` | `127.0.0.1:8651` | `PRIVATE_COUNCIL_PARTICIPANT_A_*` |
| `participant-b` | `127.0.0.1:8652` | `PRIVATE_COUNCIL_PARTICIPANT_B_*` |
| `participant-c` | `127.0.0.1:8653` | `PRIVATE_COUNCIL_PARTICIPANT_C_*` |
| `participant-d` | `127.0.0.1:8654` | `PRIVATE_COUNCIL_PARTICIPANT_D_*` |

每个 Profile 都会得到同一个版本化的 `private-participant` Skill 和一个独立生成的 API Server Token。上游模型凭据不会复制到面向浏览器的 `.runtime/private-council.env`。

## 仍需实时验证的内容

真实试运行时，需要同时记录以下证据：

1. 每个项目网关都运行在预期端口，并能响应 health/capability 检查；
2. 每个端点的真实 `/v1/chat/completions` 调用都返回有效的 Private Council Envelope；
3. BFF 将 Envelope 持久化到正确的参与者和轮次下；
4. 任何公开投影都不包含私有 Contract 或原始 Agent 响应；
5. 完整的接受或死锁流程通过应用完成，而不只是直接调用 Hermes。

如果任一端点不可用，或一次重试后仍返回无效 Envelope，应用会 fail-closed 到手工评估，不会静默替换成另一个 Profile。
