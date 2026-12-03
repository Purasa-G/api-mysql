# AI 中转站用户信息管理系统

面向嵩山实验班数据库课程设计。系统包括用户端、渠道管理、财务管理、系统管理和模拟模型调用。数据库固定使用 **MySQL 8.4 + InnoDB**，服务端使用 Python 3.12、FastAPI、SQLAlchemy、PyMySQL 和 Alembic。

## 本机运行

- 管理台 [http://127.0.0.1:8016/](http://127.0.0.1:8016/)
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

初始化依次创建本地实例、数据库和独立账号，执行四批 Alembic 迁移，再创建演示数据。重复初始化保留已有用户、价格、订单和流水。源码中的 `sql/schema_mysql.sql` 是交付时导出的物理结构，项目启动由 Alembic 管理版本。

## 演示流程

1. 用 `demo` 登录，在「额度与流水」提交模拟充值申请。
2. 用 `finance` 登录，在「账务管理」审批。该角色还可发放兑换码、调账、退款和核对异常进程。
3. 回到普通用户的「API Key」签发令牌，复制只展示一次的原文。「模拟模型调用」接受令牌、提示词和请求编号。
4. 用相同令牌、编号及请求体再次提交。调用返回原结算状态，账本只保留一笔扣费。
5. 用 `channel` 登录，维护模型、映射、渠道优先级和模拟响应。用 `admin` 登录，管理分组、用户状态和审计日志。

模型调用和充值均为本地模拟。示例对话模型为 `relay-chat`。模拟输入 token 按 UTF-8 字节数除以 4 后向上取整，模拟成功输出为 80 token 或请求输出上限中的较小值。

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
