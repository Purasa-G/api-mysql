# 数据库设计

## 实体关系

```mermaid
erDiagram
    roles ||--o{ users : grants
    user_groups ||--o{ users : contains
    users ||--|| wallets : owns
    users ||--o{ api_keys : owns
    users ||--o{ recharge_orders : submits
    users ||--o{ redeem_codes : redeems
    users ||--o{ quota_ledger : receives
    users ||--o{ operation_logs : operates
    api_keys ||--o{ api_key_models : authorizes
    models ||--o{ api_key_models : is_allowed
    models ||--o{ channel_models : maps
    channels ||--o{ channel_models : provides
    user_groups ||--o{ group_model_prices : prices
    models ||--o{ group_model_prices : prices
    api_keys ||--o{ api_requests : authenticates
    channel_models ||--o{ api_requests : routes
    group_model_prices ||--o{ api_requests : snapshots
    api_requests ||--o| demo_dispatches : dispatches
    api_requests ||--o| upstream_dispatches : dispatches
    api_requests ||--o{ quota_ledger : settles
```

## 关系模式与字段字典

| 表 | 主键与关系 | 关键字段与规则 |
| --- | --- | --- |
| roles | id | code 与 name 标记用户、渠道、财务与系统角色。code 唯一 |
| user_groups | id | code、name、max_balance、active。额度上限用于充值、兑换、调增 |
| users | id，关联 role_id、group_id | username、email 唯一。另存 password_hash、nickname、phone、status、注册及最近登录时间 |
| wallets | user_id 主键兼外键 | credited、spent、reserved。总净入账额不得小于净消费额与预占额之和 |
| models | id | code、name、kind、context_length、active。code 唯一 |
| channels | id | code、name、provider、endpoint、secret_ref、priority、quota_hint、status、scenario |
| channel_models | id，关联 channel_id、model_id | 渠道和模型组合唯一，记录 upstream_model 与 active |
| group_model_prices | id，关联 group_id、model_id | 组合加 version 唯一。版本保留 allowed、input_price、output_price、multiplier、published_at |
| api_keys | id，关联 user_id | name、key_prefix、唯一 key_digest、credit_limit、spent、reserved、status、expires_at、last_used_at |
| api_key_models | key_id、model_id 组成主键 | 限制令牌可用模型范围 |
| recharge_orders | id，关联 user_id、operator_id | order_no 唯一。记录 amount、status、created_at、processed_at |
| redeem_codes | id，关联 created_by、redeemed_by | digest 唯一，另存 code_prefix、amount、redeemed_at |
| api_requests | id，组合外键校验令牌归属与渠道模型 | (user_id, request_id) 唯一。保存请求摘要、价格版本和数值快照、token、reserve_amount、charge、状态、耗时、IP、错误、起止时间 |
| demo_dispatches | request_pk 主键兼外键 | 每个请求最多一个模拟上游结果，持久化状态、token 用量和时间 |
| upstream_dispatches | request_pk 主键兼外键 | 记录真实上游的发送状态、恢复期限、结果、用量和错误。超期且结果未知的调用进入待核对 |
| quota_ledger | id，关联用户、调用、操作者 | event_key 唯一。记录 kind、delta、balance_before、balance_after、note 与时间 |
| operation_logs | id，关联 actor_id | action、object_type、object_id、reason、result 及时间。账务和状态变更与审计记录同事务提交 |

业务表使用 InnoDB 和 utf8mb4。额度保留四位小数，单价保留八位小数，时间在 MySQL 中按 UTC 保存。接口输出额度字符串，页面按北京时间显示。历史引用采用外键限制，各类常用列表按过滤字段与时间建组合索引。

## 事务时序

1. 预占时按用户、钱包、令牌、请求的顺序加锁，在同一事务登记唯一请求并占用钱包和令牌额度。
2. 完成预占后，模拟渠道登记响应记录。真实渠道在发送前记录转发状态，收到响应后登记用量。结算按本次价格快照计算费用，钱包、令牌、扣费流水和请求终态在同一事务提交。
3. 明确失败释放预占。未知结果、缺失用量、超额用量均进入待核对。恢复任务处理已经持久化的结果，财务可在预占范围内审结。
4. 充值、兑换、手工调整和退款使用独立事件键。退款冲回钱包和令牌已用额度，并追加流水。历史流水的业务账号只能查询和插入。
