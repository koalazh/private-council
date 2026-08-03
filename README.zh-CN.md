# Private Council MVP

English: [README.md](README.md) | 简体中文

Private Council 允许每位参与者私下告诉自己的 AI Agent 真正的需求，再找出全组都能明确接受的选项，同时不暴露每个人的原始约束。

这是一个边界明确的四人旅行 MVP：

- 固定参与者 A/B/C/D，以及固定的 Hermes Profile 绑定；
- 默认问题：2026-10-01 至 2026-10-07，深圳出发；
- 默认候选：云南、川西、甘肃；
- 最多进行两轮完整的批量评估；
- 房间、身份、候选集、可行性、Pareto 比较、排序、披露、同意、删除和审计由应用负责；
- Hermes Agent 只负责私有偏好解释和候选评估。

MVP 提供逻辑隔离和最小披露，不提供密码学隐私、MPC、ZKP，也不保证平台运营者、操作系统管理员或其他拥有特权的本地操作者无法获取数据。

## 运行 Demo

```bash
uv sync
export PRIVATE_COUNCIL_AGENT_MODE=fixture
uv run uvicorn app.main:app --host 127.0.0.1 --port 8788
```

打开 [http://127.0.0.1:8788](http://127.0.0.1:8788)，创建房间，并将每位参与者自己的邀请 Token 分别交给对应的人。fixture 模式是确定性的，不会调用模型提供商。执行过 Hermes 配置后，也可以使用 `scripts/run_app.sh` 启动应用并加载 `.runtime/private-council.env`。

## 使用本地 Hermes Profile

配置过程限定在本项目内，不会修改已有的全局 Hermes Profile：

```bash
scripts/setup_profiles.sh
scripts/start_profiles.sh
scripts/status_profiles.sh
scripts/run_app.sh
```

`setup_profiles.sh` 会在 `.runtime/hermes` 下创建 `participant-a` 到 `participant-d`，为每个 Profile 分配独立的 API Server 端口和 Bearer Token，安装版本化的 `private-participant` Skill，并只将面向应用的 Profile API Token 写入 `.runtime/private-council.env`。配置时在 shell 中通过 `PRIVATE_COUNCIL_MODEL_API_KEY` 提供上游模型凭据；该凭据只写入 Profile 各自的 `.env` 文件。只使用 `scripts/stop_profiles.sh` 停止本项目的网关。

本地 Hermes 能力边界见 [docs/zh/hermes-capabilities.md](docs/zh/hermes-capabilities.md)，四人试运行流程见 [docs/zh/pilot-guide.md](docs/zh/pilot-guide.md)。

## HTTP 接口

公开接口：

- `POST /api/rooms` 创建固定的四人房间，并返回一次性的组织者/参与者 Token；
- `GET /api/rooms/{room_id}/public` 只返回公开房间状态、候选事实、聚合冲突标签、决策视图和同意计数。

组织者认证接口，使用 `X-Organizer-Token`：

- `GET /api/rooms/{room_id}/organizer`
- `GET /api/rooms/{room_id}/audit`
- `POST /api/rooms/{room_id}/evaluate`
- `POST /api/rooms/{room_id}/candidates`
- `DELETE /api/rooms/{room_id}`

参与者认证接口，使用 `X-Participant-Token`：

- 私有 Contract 的读取、更新和确认；
- 绑定到固定 Profile 的私有聊天；
- 私有评估拒绝项的复核；
- 严格的手工 Envelope 兜底；
- 最终的 `accept`、`accept_with_public_condition` 或 `reject` 同意。

浏览器登录后使用签名的 HttpOnly 会话 Cookie；Hermes API Token 不会进入浏览器 URL 或表单。

## 验证

```bash
uv run --group dev pytest -q
uv run --group dev ruff check app scripts tests
uv run --group dev python -m compileall -q app
```

测试覆盖确定性评分和披露、固定身份/Profile 权限、重试与手工 Envelope 边界、接受、两轮死锁以及删除墓碑。

## 项目结构

- `app/models.py`：严格的 Preference Contract、Envelope、候选、同意和请求 Schema；
- `app/decision.py`：可行性、Pareto 支配和三个确定性视图；
- `app/service.py`：房间生命周期、Hermes 调用、手工兜底、所有者复核、同意、删除和公开投影；
- `app/db.py`：带 Token 哈希、私有 JSON 归属和审计事件的 SQLite 持久化；
- `app/hermes.py`：固定四端点客户端、批量 Envelope Prompt、一次重试和安全失败分类；
- `profiles/private-participant/`：由应用拥有、会复制到各 Hermes Profile 的版本化 Participant Skill/SOUL；
- `docs/en/` 和 `docs/zh/`：英文与简体中文的架构、能力证据、隐私边界和试运行手册。
