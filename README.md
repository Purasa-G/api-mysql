# AI 中转站用户信息管理系统

面向嵩山实验班数据库课程设计。Relay API 提供公开模型广场、API Key、渠道映射、分组价格、额度和用量结算。数据库使用 **MySQL 8.4 + InnoDB**，服务端使用 Python 3.12、FastAPI、SQLAlchemy、PyMySQL 和 Alembic。

## 本机运行

- [首页](http://127.0.0.1:8016/) · [模型广场](http://127.0.0.1:8016/model-plaza) · [控制台](http://127.0.0.1:8016/console) · [接入文档](http://127.0.0.1:8016/guide)
- API 文档 [http://127.0.0.1:8016/docs](http://127.0.0.1:8016/docs)
- MySQL 仅监听 `127.0.0.1:33316`，演示库为 `ai_relay`。
- 五个演示账号和随机生成的本机初始密码位于 `docs/local-accounts.txt`。凭证文件、.env、数据库数据和备份不纳入版本控制。

停止后可从项目根目录运行以下命令。配置文件由初始化脚本生成。

```powershell
.\scripts\start.ps1
```

在另一台 Windows 主机上，从 [MySQL 官方下载页](https://dev.mysql.com/downloads/mysql/8.4.html) 获取 8.4 Windows ZIP 并解压到项目的 `.runtime` 目录，或在第一次启动前设置 `MYSQL_BIN` 指向对应版本的 `bin` 目录。装好 Python 3.12 和 uv，从项目根目录依次运行。

```powershell
.\scripts\setup.ps1
.\scripts\start.ps1
```

初始化依次创建本地实例、数据库和独立账号，执行 Alembic 迁移，再创建演示数据。已有实例升级时也运行 `.\scripts\setup.ps1`，即可迁移数据库并补齐权限。源码中的 `sql/schema_mysql.sql` 是导出的物理结构，项目启动由 Alembic 管理版本。

## 配置真实上游

在项目根目录的 `.env` 配置一个已获授权的 OpenAI 兼容上游。每个别名定义一个 Base URL、支持的协议和可选的输出上限字段。下面的地址、模型名与密钥均为示例。

```dotenv
RELAY_UPSTREAMS='{"example":{"base_url":"https://provider.example/v1","api_key_env":"RELAY_UPSTREAM_KEY_EXAMPLE","protocols":["chat","responses"],"chat_limit_field":"max_completion_tokens"}}'
RELAY_UPSTREAM_KEY_EXAMPLE=replace-with-your-provider-key
```

- `base_url` 填服务商给出的 API 基地址，包含服务商要求的版本路径。网关会追加 `/chat/completions` 或 `/responses`。
- `protocols` 按上游能力填写，默认仅 `["chat"]`。Chat 的输出上限字段默认为 `max_tokens`，可设为 `max_completion_tokens`。流式 Chat 上游需支持返回最终用量。
- 服务端通过 `RELAY_UPSTREAM_KEY_*` 环境变量读取上游密钥。公网地址使用 HTTPS 和密钥。本机测试可配置回环 HTTP 地址。

本地 Ollama 也可以作为上游。运行 `ollama serve` 后，将 Base URL 设为 `http://127.0.0.1:11434/v1`，模型映射填写已下载的模型名，例如 `qwen2.5-coder:7b`。根据已安装的 Ollama 版本配置支持的协议。

保存配置后重启网关，按以下顺序开通模型。

1. 用 `channel` 进入「渠道与模型」，添加地址为 `relay://example` 的渠道。为模型创建对外 ID，再把它映射为服务商的实际模型 ID。数字较小的渠道优先，同一模型的候选渠道需支持请求协议。
2. 用 `finance` 进入「分组与定价」，为对应用户分组发布输入和输出单价，单位是每 token 的额度，模型广场会换算成每百万 token 的分组价。
3. 用普通账号创建授权该模型的 API Key，获得额度后，以 `http://127.0.0.1:8016/v1` 为 Base URL 发送请求。`GET /v1/models` 会列出此 Key 可调用的模型。

生成支持文本 Chat Completions 和 Responses，以及对应的 SSE 流。调用前按 UTF-8 字节数加消息开销预估输入，再预占输出上限，完成后按上游用量结算。上游明确拒绝时释放预占，结果不明、缺少用量或费用超出预占时进入待核对。可在「调用记录」用响应头 `X-Request-ID` 核对。客户端可事先指定请求编号，重复提交真实请求将返回现有状态和 HTTP 409，避免重复调用。

## 演示流程

1. 用 `demo` 登录，在「额度与流水」提交模拟充值申请。
2. 用 `finance` 登录，在「账务管理」审批。该角色还可发放兑换码、调账、退款和核对异常进程。
3. 回到普通用户的「API Key」签发令牌，复制只展示一次的原文。「测试模型调用」接受令牌、提示词和请求编号。
4. 用相同令牌、编号及请求体再次提交。调用返回原结算状态，账本只保留一笔扣费。
5. 用 `channel` 登录，维护模型、映射、渠道优先级和模拟响应。用 `admin` 登录，管理分组、用户状态和审计日志。

初始配置的 `relay-chat` 使用本地模拟渠道，充值走人工审批演示。模拟输入 token 按 UTF-8 字节数除以 4 后向上取整，模拟成功输出为 80 token 或请求输出上限中的较小值。

## 维护

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\scripts\backup.ps1
.\.venv\Scripts\python.exe -m scripts.backup restore .\backups\relay-实际文件名.sql
.\.venv\Scripts\python.exe -m scripts.backup verify
```

pytest 使用 `ai_relay_test`，测试数据与演示数据隔离。备份使用 MySQL 一致性逻辑快照。恢复脚本仅写 `ai_relay_restore`，发现恢复库内已有表便退出。核对主库与恢复库前请暂停新增演示写入。

定时备份脚本以当前 Windows 用户每日 02:00 运行，依赖该用户处于登录状态。按需使用 `.\scripts\schedule_backup.ps1` 注册任务，在任务计划程序中管理。

- [数据库设计与字段字典](docs/database.md)
- [验收记录](docs/acceptance.md)
- [备份与恢复说明](docs/operations.md)
- [答辩演示流程](docs/demo.md)
