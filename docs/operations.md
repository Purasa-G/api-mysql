# 本机运维

## 运行环境

- Python 3.12 和依赖锁定文件由 setup.ps1 准备。
- MySQL 8.4 运行在项目自己的数据目录 .runtime/mysql-data，默认只允许本机连接。
- relay_migrator 负责迁移。relay_app 访问业务表，流水和审计日志仅具查询及插入权限。relay_backup 只读主库。relay_restore 只写隔离库。
- .runtime/app.stderr.log 是本机后台 Web 服务日志，.runtime/mysql-error.log 是数据库日志。

## 备份与还原

1. 生产库验收期间停止新增写入。运行 scripts/backup.ps1，在 backups 下生成带 UTC 时间戳的 SQL。
2. 手工确认目标是空的 ai_relay_restore。运行 scripts.backup 的 restore 子命令。恢复账号无法改写主库。
3. 执行 verify，比较账号、订单、调用、账务和审计记录数以及钱包与流水指纹。核验结果写入 .runtime/acceptance-restore.json。
4. 备份期间暂停表结构迁移。定时任务采用当前用户登录态运行，每日 02:00，设备休眠或关机时由 Windows 按任务可用性补跑。
5. backup.py 调用 MySQL 客户端时使用临时配置文件传入凭据，执行结束清理配置，凭据不进入命令行和日志。

## 故障恢复

预占会保存在数据库。恢复任务按配置间隔扫描超过最小等待时间的请求，默认每 60 秒扫描一次，最小等待时间为 60 秒。已有可靠用量的调用继续结算，未曾发送的请求释放预占。

真实渠道在发送前记录恢复期限。期限内继续等待上游结果。期限届满后仍缺少结果的请求进入财务待核对列表，缺少用量或实际费用超出预占时也按同样流程处理。

验收库 ai_relay_test 仅用于自动检查。负载数据和验收账号保留在该库，演示页面连接 ai_relay。
