# 第3.4：取消订单与库存释放

本说明保留给项目完成后集中学习。当前开发不等待你做练习。

## 1. 已实现的行为

`POST /api/v1/orders/{order_id}/cancel` 只允许普通用户取消自己的待支付订单。状态、库存和 `order_cancelled` 审计在同一事务内提交；任何一步失败都回滚。

| 情况 | 结果 |
|---|---|
| 自己的pending订单 | 200，状态cancelled，按历史明细数量返还当前库存，新增一条取消审计 |
| 自己的cancelled订单再次取消 | 200，返回原订单，不再增加库存或审计 |
| paid或refunded订单 | 409，不改数据；第3d脚本用隔离夹具；第4a另有真实支付后取消409验证，第4b另验真实退款后取消409 |
| 别人的订单或不存在的订单 | 404，错误提示相同 |
| 缺失、失效Token | 401 |
| 管理员调用 | 403 |
| 非法订单ID、任何查询参数、非空请求体 | 422 VALIDATION_ERROR，并带fields |
| SQLite锁等待/重试耗尽 | 503，Retry-After: 1；稍后重试同一取消地址 |

order_id沿用规范正十进制字符串，范围1～2147483647，不接收01、+1、小数等。不需要Idempotency-Key，幂等由订单状态控制；即使带上该请求头，也不用于取消判断。请求体必须为空，`{}`、`null`、空白文本都算非空，不应发送。

响应是完整OrderResponse，status变为cancelled；原始金额、创建时间、名称/单价/数量快照都保留。取消响应禁止缓存；成功日志附order_id，取消审计关联首次成功取消的X-Request-ID。

## 2. 为什么库存不会重复增加

服务重新检查用户与会话，在事务中读取归属订单；只有 `WHERE status='pending'` 的条件UPDATE成功后，才能返还库存。已取消直接读取历史结果。库存使用 `stock = stock + 历史数量`，不同订单释放同一商品时不会用旧值覆盖新值。

商品后来改名、改价或下架，都不影响释放已占用的数量。释放不会把当前库存重置成初始种子库存。存储数量与库存若不是合法整数，或库存累加超出SQLite有符号64位整数范围，返回500并回滚，不悄悄转换成浮点库存。

SQLite写锁等待1秒，取消最多3次完整事务尝试，重试前全回滚并重验会话。认证读取遇独占锁也返回503。实际有限双请求竞争结果保存在报告，不能代替后续真实MySQL验收。

## 3. 与创建请求键的关系

取消后，使用原创建键和原清单再次POST /orders，仍返回同一张cancelled订单（200），不会重新创建或重新扣库存。真正要再次购买，应生成新创建键。原键换了清单仍是409。

取消不是删除订单，不会抹去创建审计，也不会生成支付或退款流水。取消阶段没有新增依赖或迁移；后续第4.1增加0005_payments，第4.2已升级到0006_refunds。

## 4. 运行和验证

在项目目录启动：

```powershell
.\.venv\Scripts\python.exe -m app.db init
.\.venv\Scripts\python.exe -m app
```

另一个PowerShell窗口登录，创建一张新订单后取消两次：

```powershell
$base = 'http://127.0.0.1:8765/api/v1'
$login = Invoke-RestMethod -Method Post -Uri "$base/auth/login" -ContentType 'application/json' -Body '{"username":"student_a","password":"Study-A-2027!"}'
$auth = @{ Authorization = "Bearer $($login.access_token)" }
$createHeaders = @{ Authorization = "Bearer $($login.access_token)"; 'Idempotency-Key' = [guid]::NewGuid().ToString() }
$order = Invoke-RestMethod -Method Post -Uri "$base/orders" -Headers $createHeaders -ContentType 'application/json' -Body '{"items":[{"product_id":2,"quantity":1}]}'
Invoke-RestMethod -Method Post -Uri "$base/orders/$($order.id)/cancel" -Headers $auth
Invoke-RestMethod -Method Post -Uri "$base/orders/$($order.id)/cancel" -Headers $auth
```

两次取消均200、status均cancelled；仅第一次释放一件鼠标库存。示例会修改当前演示库，取消后保留历史订单与两条审计（创建、取消）。

自动验证使用独立临时数据库：

```powershell
$env:PYTHONUTF8='1'
.\.venv\Scripts\python.exe -W error scripts/check_stage3d.py
```

脚本用真实HTTP和独立SQL检查状态、原始快照、库存及审计。第二项库存释放/审计INSERT故障仅在临时库制造，验证完整回滚后移除；测试结束停止临时服务并删除临时库。

结果见 [取消验证记录](../reports/stage-3d/README.md)。新环境完整回归证据见上级 `runtime/rebuild-verification.json`。

第4.1 [模拟支付](11-payments.md)已完成，包含唯一流水与支付/取消竞争验证。第4.2 [全额退款](12-refunds.md)已实现，下一步第4.3管理员对账。
