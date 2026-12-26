# 第3.3：下单、库存、幂等与订单归属

本阶段开放真实下单与订单查询。第3.4已实现 [取消与释放库存](10-cancel-orders.md)，[模拟支付](11-payments.md)已实现，[全额退款](12-refunds.md)已实现；待支付订单在主动取消之前持续占用库存。建议先使用脚本自动建立的临时数据库练习验证，再操作正式演示库。

## 1. 本次业务链路

普通用户登录 → 传商品ID和数量 → 服务端重新计价 → 在一个事务中保存订单、扣库存、保存名称/单价快照和成功审计 → 提交后返回订单。

任何一步失败都回滚。报价只是当时的估算，不占库存；创建订单用提交时重新读取的价格和库存。订单成功后再改商品，历史快照不会自动变化。

新增 `0004_audit_events` 迁移保存审计：操作者、订单、事件类型、请求编号、UTC Unix秒。创建事件为 `order_created`。订单、明细、库存与审计一起提交，重复请求不新增创建审计。

## 2. 接口契约

| 接口 | 权限与结果 |
|---|---|
| POST /api/v1/orders | 普通用户，首次成功201，相同成功请求重放200 |
| GET /api/v1/orders | 普通用户自己的订单列表 |
| GET /api/v1/orders/{order_id} | 自己的订单明细，别人或不存在均404 |
| GET /api/v1/admin/orders | 管理员查看全部订单；普通用户403 |

管理员不能通过普通用户接口替用户下单。无效/缺失Token返回401。订单响应禁止缓存（Cache-Control: no-store）。

创建body与报价一样：只允许items，1～20个不同商品，每项只允许product_id和quantity，严格整数，范围分别1～2147483647与1～99。传入价格、总额、用户ID等额外字段均422。原价超过1000000分同样422，但属于HTTP_422业务错误；字段错误是VALIDATION_ERROR并带fields。

必须传且只能传一个 `Idempotency-Key` 请求头，长度1～64，仅允许英文字母、数字、下划线和连字符，区分大小写。不要放空格或中文；缺失、重复、格式错误422。

| 请求情况 | 返回及数据库变化 |
|---|---|
| 新用户+键，合法清单 | 201；一张订单、一组明细、扣库存、一条创建审计 |
| 同用户+键，同商品和数量（清单顺序可不同） | 200；返回原订单，不再扣库存、不写第二条审计 |
| 同用户+键，商品或数量不同 | 409；没有新写入 |
| 不同用户，同键 | 各自独立创建 |
| 创建失败并回滚，修正条件后同键重试 | 可以重新创建；失败不会占用键 |
| 原订单成功后，商品改价/下架/卖完，再重放 | 200；仍返回历史订单，不拿商品现状拒绝历史成功请求 |

服务端只对规范化的商品ID和数量计算SHA256摘要。响应不暴露请求键、摘要、密码或Token。请求键是一次操作的标识，不是支付凭证。

返回订单字段：id、user_id、status、created_at、currency、items、subtotal_cents、discount_cents、shipping_cents、total_cents。items含product_id、name（历史名称）、unit_price_cents、quantity、line_total_cents，按商品ID升序；所有金额仍为整数分。

列表返回items（完整订单）、total、page、page_size，按订单ID倒序。page默认1，范围1～1000000；page_size默认20，范围1～100。URL参数只接受规范正十进制整数，如1、20；拒绝01、+1、小数、重复参数及未知参数。order_id也按此格式验证，范围1～2147483647。

## 3. 自己动手重复下单

打开两个PowerShell窗口。第一个在项目目录启动：

```powershell
$env:PYTHONUTF8='1'
.\.venv\Scripts\python.exe -m app.db init
.\.venv\Scripts\python.exe -m app
```

当前目录为 `E:\深圳小张\order-quality-lab`；换电脑用实际解压位置。第二个窗口执行：

```powershell
$base = 'http://127.0.0.1:8765/api/v1'
$login = Invoke-RestMethod -Method Post -Uri "$base/auth/login" -ContentType 'application/json' -Body '{"username":"student_a","password":"Study-A-2027!"}'
$headers = @{ Authorization = "Bearer $($login.access_token)"; 'Idempotency-Key' = [guid]::NewGuid().ToString() }
$body = '{"items":[{"product_id":2,"quantity":1}]}'
$first = Invoke-WebRequest -UseBasicParsing -Method Post -Uri "$base/orders" -Headers $headers -ContentType 'application/json' -Body $body
$first.StatusCode
$first.Content
$again = Invoke-WebRequest -UseBasicParsing -Method Post -Uri "$base/orders" -Headers $headers -ContentType 'application/json' -Body $body
$again.StatusCode
$again.Content
```

在初始种子数据下，第一次201、第二次200，订单ID相同。鼠标4900分，优惠0，运费1000，应付5900；两次请求合计只扣一件库存。若你已修改商品数据，以数据库现价为准；不要硬套初始答案。

继续查看自己的订单：

```powershell
$order = $first.Content | ConvertFrom-Json
Invoke-RestMethod -Uri "$base/orders/$($order.id)" -Headers $headers
Invoke-RestMethod -Uri "$base/orders?page=1&page_size=20" -Headers $headers
```

本练习会在当前数据库创建一张订单并扣库存。不要每次失败都换键；网络超时并不能证明服务端没有提交，应该先用相同键和清单重试。另一次真实购买才生成新键。

## 4. 自动验证与SQL核对

```powershell
.\.venv\Scripts\python.exe scripts/check_stage3c.py
```

脚本启动临时服务、建立独立数据库，执行真实HTTP，并用独立sqlite3查询核对库存、金额、快照和审计。会在临时库注入触发器，故意让第二个商品UPDATE或审计INSERT失败，观察500之后是否完整回滚。它不会在正式演示库制造故障。

具体实际结果见 `reports/stage-3c/verification.json`。旧阶段恢复回归与新电脑环境演练见上级 `runtime/rebuild-verification.json`。

已有 `sql/01-order-snapshots.sql` 可检查快照和明细汇总。审计可以只读查询：

```sql
SELECT o.id, o.user_id, o.status, o.total_cents,
       a.event_type, a.actor_id, a.request_id, a.created_at
FROM orders o LEFT JOIN audit_events a ON a.order_id = o.id
ORDER BY o.id, a.id;
```

练习：记录第一次响应的X-Request-ID，与order_created审计的request_id核对；第二次返回200时为什么没有第二条创建审计？再用student_b登录，查询student_a的订单，预期404。

## 5. 事务与并发的实际边界

库存UPDATE带“在售且库存足够”等条件，不是先读库存后无条件覆盖。SQLite写锁等待最多1秒；创建流程遇到SQLITE_BUSY/LOCKED最多尝试3个完整事务，重试前全回滚并重新检查账号/会话。耗尽返回503并带Retry-After: 1，客户端稍后用相同键重试。认证或冲突重查遇到锁也返回503；这些位置不保证进入完整的3次创建重试。其他数据库错误仍然是失败，不伪装成成功。

本阶段仅以实际测试记录证明有限的SQLite竞争场景。MySQL的行锁、隔离级别和高并发结果仍需第5阶段在真实环境验收；唯一约束或SQLite通过都不能替代它。数据库单行CHECK仍不能独立保证跨行汇总，业务和独立SQL检查缺一不可。

第3.4取消已完成。第4.1模拟支付已完成。第4.2全额退款已实现，下一步第4.3管理员对账。
