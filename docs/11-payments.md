# 第4.1：模拟支付与唯一流水

本项目的支付是本地数据库记账，不会扣银行卡、微信或支付宝的钱。它用于练习状态、金额、重复请求、权限和事务一致性。第4.2 [全额退款](12-refunds.md)已实现，管理员对账将在第4.3实现。

## 接口与响应

`POST /api/v1/orders/{order_id}/pay`，带普通用户的 Bearer Token。订单必须属于当前用户；管理员不能代付。ID规则同订单详情：规范正十进制，1～2147483647，不接受前导零、小数或符号。

没有请求体，也不接受查询参数。`{}`、`null`、空格、客户端金额等都返回422；连空JSON也不要发送。不需要 `Idempotency-Key`，传入该头也不会改变支付行为；以订单ID唯一识别这笔支付。

首次成功与重复支付均返回200，内容如下（数值仅为示例）：

```json
{"id":1,"order_id":1,"amount_cents":5900,"created_at":1790000000,"currency":"CNY"}
```

`id`是支付流水ID，`order_id`是订单ID，两者不保证相同。金额为整数分，时间为UTC Unix秒。重复支付保留最初的流水ID、金额和时间。订单状态通过 `GET /api/v1/orders/{order_id}` 查看。

| 条件 | 结果与数据变化 |
|---|---|
| 自己的pending订单 | 200，状态paid，新增一笔payments和一条order_paid审计 |
| 自己的paid订单，已有一致流水 | 200，返回原流水，无写入 |
| cancelled或refunded | 409，无写入 |
| 缺失、失效、过期Token | 401 |
| 管理员 | 403 |
| 他人订单或不存在订单 | 同为404 |
| 非法ID、请求体或查询参数 | 422，不回显输入 |
| 数据库持续忙 | 503，Retry-After: 1，可对同单重试 |
| 写流水/审计失败，或paid订单缺失/损坏流水 | 500，未提交修改回滚，不伪造成功 |

## 金额与库存

支付复制已经保存的 `orders.total_cents`，包括运费，不读取客户端金额，也不重新按商品现价报价。例如种子商品2单价4900分、数量1，原价4900、优惠0、运费1000，应付和支付金额都是5900分；商品3数量1则为20000−2000+0=18000分。

库存已在下单时扣除，支付不再扣库存。之后商品改名、改价或下架不会改变订单快照和支付金额。支付后取消返回409；原创建键重放返回状态为paid的原订单，不再次下单。

## 数据与事务

0005_payments在0004之上增加payments表，不改写旧迁移。字段是id、order_id、amount_cents、created_at；order_id有外键和唯一约束，金额、时间为正整数。SQLite另有存储类型CHECK，避免把小数分写进流水。单行约束不能证明流水金额等于订单金额，这仍由服务和独立SQL共同检查。

服务先结束身份依赖开启的读事务，每次尝试重新检查会话与角色。查询归属与当前状态后，以 `WHERE status='pending'` 条件更新订单；只有更新成功才写支付和审计，全部完成后提交。写入失败则状态、流水、审计一起回滚。唯一约束只是最后保护，不把任意IntegrityError当作重复支付成功。

支付和取消竞争同一pending状态。先成功改变并提交状态的一方胜出；另一方重新读取后按状态返回409。两个支付请求最终可以都收到200，但只能对应同一笔流水和一条支付审计。SQLite连接等待1秒，BUSY/LOCKED最多3次完整事务尝试，耗尽返回503；每次重试前回滚，避免继续使用旧读快照。

这套行为已用有限的SQLite双请求实验验证，不能据此宣称MySQL或生产负载通过。真实MySQL在第5阶段验收。

## 留到项目完成后使用的操作

先按 [下单说明](09-create-orders.md) 登录并创建订单，得到 `$token` 和订单ID。支付命令不传 `-Body`：

```powershell
$orderId = 1 # 换成刚创建的订单ID
$headers = @{Authorization = "Bearer $token"}
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8765/api/v1/orders/$orderId/pay" -Headers $headers
```

独立核对示例：

```sql
SELECT o.id, o.status, o.total_cents,
       COUNT(p.id) AS payment_count, COALESCE(SUM(p.amount_cents), 0) AS paid_cents
FROM orders o LEFT JOIN payments p ON p.order_id = o.id
GROUP BY o.id, o.status, o.total_cents ORDER BY o.id;

SELECT order_id, event_type, request_id, created_at
FROM audit_events ORDER BY id;
```

完整自动检查使用隔离临时数据库，不修改正式演示库：

```powershell
.\.venv\Scripts\python.exe scripts/check_stage4a.py
```

实际结果见 [验证记录](../reports/stage-4a/README.md) 与对应verification.json。故障触发器和不一致数据只用于隔离测试，不能作为自然发现的线上缺陷写进简历。

第4.2全额退款已实现：唯一退款流水、历史数量释放、重复退款与事务回滚。下一步第4.3管理员对账，第4阶段整体仍未完成。
