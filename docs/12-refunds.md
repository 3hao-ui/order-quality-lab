# 第4.2：全额退款与库存返还

退款是本地模拟记账，不连接银行或支付平台。它把已支付订单变为refunded，记录一笔正数退款，并按下单时的商品数量返还库存。退款包括运费，不支持部分退款。管理员对账将在第4.3实现。

## 接口契约

`POST /api/v1/orders/{order_id}/refund`，携带普通用户Bearer Token。只能操作自己的订单；管理员不能代退。订单ID为1～2147483647的规范正十进制，不接受前导零、符号或小数。

不发送请求体或查询参数。`{}`、`null`、空格、客户端金额等均返回422。无需 `Idempotency-Key`；即使传入，也不会改变按订单去重的行为。

首次和重复退款均返回200，例如：

```json
{"id":1,"order_id":1,"amount_cents":5900,"created_at":1790000000,"currency":"CNY"}
```

`id`是退款流水ID，不保证等于订单ID或支付流水ID；金额为正整数分，时间为UTC Unix秒。重复调用返回最初退款流水的ID、金额和时间，订单详情另用GET查询。

| 条件 | 结果 |
|---|---|
| 自己的paid订单，原支付一致 | 200，状态refunded、返库存、新增唯一退款及order_refunded审计 |
| 自己的refunded订单，原支付/退款均一致 | 200，原退款结果，不再写库或返库存 |
| pending或cancelled | 409，不退款、不返库存 |
| 缺失/失效/过期Token | 401 |
| 管理员 | 403 |
| 他人订单或不存在 | 同为404 |
| 非法ID、任何非空body或query | 422，不回显输入 |
| 数据库持续忙或状态重试耗尽 | 503及Retry-After:1，可对同一订单重试 |
| 流水缺失/不一致、库存精度或写入异常 | 500，未提交修改完整回滚 |

## 金额和库存怎样核对

退款金额取已保存的订单应付，要求原支付金额与它一致，不采用客户端金额或商品现价。种子商品2数量1：4900+1000运费=5900分，支付与退款均为5900，净支付为0。种子商品3数量1：20000−2000优惠=18000分，支付与退款均为18000。

商品库存已在下单时扣减，支付时不扣第二次；退款把历史明细数量加到当前库存。商品之后改名、改价或下架不影响这次返还，也不改订单快照。

退款后支付和取消均409；重放最初创建订单的请求键，得到原refunded订单，不会再占库存。若确实要重新购买，应使用新的创建请求键。

## 原子性与重复保护

0006_refunds新增refunds表：id、order_id、amount_cents、created_at。order_id有外键和唯一约束；金额与时间为正数，SQLite另用存储类型CHECK拒绝小数等值。0001～0005保留原样。

服务先结束认证读事务，每次尝试重新验证会话和角色。核对订单归属、状态及支付后，以 `WHERE status='paid'` 条件更新决定谁获得本次退款；接着按商品ID顺序返库存、写Refund、写审计，最后提交。任何一步失败都回滚。库存恢复校验数量、当前库存的整数类型及64位加法上限；不把小数库存截断成整数。

已退款时只读返回原流水，同时确认原支付和退款金额仍等于订单应付。缺流水、金额不符或paid状态下已有冲突退款都不能被当作成功；唯一约束报错也不能一概吞掉。

两个退款请求可以都收到200，但只能有一条退款流水、一条退款审计和一次返库存。退款与重复支付同时发生时，退款成功；支付若读到paid可以返回原流水200，读到refunded则409。最终只能保留一笔支付和一笔退款。

SQLite锁等待1秒，BUSY/LOCKED最多3次完整事务尝试；每次先回滚再重读，耗尽503。有限双请求实验不代表真实MySQL或生产负载通过。

## 项目完成后再使用的操作

先按 [下单说明](09-create-orders.md) 创建订单，再按 [支付说明](11-payments.md) 支付。使用当前用户Token，不传Body：

```powershell
$orderId = 1 # 替换为实际已支付订单
$headers = @{Authorization = "Bearer $token"}
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8765/api/v1/orders/$orderId/refund" -Headers $headers
```

以下SQL分别聚合支付与退款，避免多表连接重复累计金额：

```sql
SELECT o.id, o.status, o.total_cents,
       COALESCE(p.cnt, 0) AS payment_count, COALESCE(p.amount, 0) AS paid_cents,
       COALESCE(r.cnt, 0) AS refund_count, COALESCE(r.amount, 0) AS refunded_cents,
       COALESCE(p.amount, 0) - COALESCE(r.amount, 0) AS net_cents
FROM orders o
LEFT JOIN (SELECT order_id, COUNT(*) cnt, SUM(amount_cents) amount
           FROM payments GROUP BY order_id) p ON p.order_id = o.id
LEFT JOIN (SELECT order_id, COUNT(*) cnt, SUM(amount_cents) amount
           FROM refunds GROUP BY order_id) r ON r.order_id = o.id
ORDER BY o.id;
```

自动验证命令：`.\.venv\Scripts\python.exe scripts/check_stage4b.py`。脚本使用独立临时库，故障夹具不会写入正式演示库。实际结果与限制见 [退款验证记录](../reports/stage-4b/README.md) 和verification.json。

下一步第4.3管理员对账：检查各状态的流水笔数和金额，识别缺失及不匹配，保存独立SQL和手算证据。第4阶段整体要等对账验收后才算完成。
