# 第2阶段：登录、权限与商品接口

本阶段已实现登录、查看当前身份、退出、匿名商品列表、管理员商品列表。
后续已实现 [报价](07-quote.md)、下单、取消和 [模拟支付](11-payments.md)，[全额退款](12-refunds.md)已实现，对账仍待实现。数据库基础见 [上一阶段说明](05-database.md)。

## 1. 启动

在正式项目目录打开第一个PowerShell窗口。当前电脑路径为 `E:\深圳小张\order-quality-lab`；新电脑使用实际解压位置。

```powershell
$env:PYTHONUTF8='1'
.\.venv\Scripts\python.exe -m app.db init
.\.venv\Scripts\python.exe -m app
```

初始化升级到当前 `0006_refunds`；其中0002增加会话表，0003增加订单与明细表，0004增加审计表，0005增加支付表，0006增加退款表，保留已有数据。服务启动不自动建表；未初始化时，数据库接口不可用，`/health` 只检查服务是否存活。

服务运行后，在浏览器打开 `http://127.0.0.1:8765/docs` 可查看接口。在第二个PowerShell窗口按下面顺序操作，第一个窗口保持运行。
如果使用了其他端口，修改下面 `$base` 中的8765。

## 2. 先匿名看商品

```powershell
$base = 'http://127.0.0.1:8765/api/v1'
Invoke-RestMethod "$base/products" | ConvertTo-Json -Depth 5
```

默认返回商品ID 1、2、3、4、6，包括缺货商品4；下架商品5不出现在公开列表。缺货仍可展示，但后续下单会检查库存。价格单位为分。

## 3. 登录后查看自己

```powershell
$body = '{"username":"student_a","password":"Study-A-2027!"}'
$login = Invoke-RestMethod "$base/auth/login" -Method Post -ContentType 'application/json' -Body $body
$headers = @{ Authorization = "Bearer $($login.access_token)" }
Invoke-RestMethod "$base/auth/me" -Headers $headers
```

应显示当前用户的 `id`、`username`、`role`，其中用户名为 `student_a`、角色为 `customer`。
Token像一张临时通行证。后续请求通过Authorization请求头携带它，不把密码反复放进每个请求。
有效期是24小时；重新登录会得到独立Token。数据库只保存Token的SHA256摘要，时间字段是UTC Unix秒。

接口只接受两个字符串字段：用户名长度1～64，密码长度1～128；未定义字段、错误类型、空字符串返回422。用户名与密码不自动去除空格。
错误密码、不存在的用户、禁用用户统一返回401和相同提示，不透露账号是否存在。

## 4. 比较403和401

普通用户带着有效Token访问管理员接口：

```powershell
Invoke-RestMethod "$base/admin/products" -Headers $headers
```

应返回 **403**；PowerShell出现HTTP错误提示是本练习的预期结果，表示“身份有效，但角色无权限”。
再登录管理员：

```powershell
$adminBody = '{"username":"admin","password":"Study-Admin-2027!"}'
$adminLogin = Invoke-RestMethod "$base/auth/login" -Method Post -ContentType 'application/json' -Body $adminBody
$adminHeaders = @{ Authorization = "Bearer $($adminLogin.access_token)" }
Invoke-RestMethod "$base/admin/products" -Headers $adminHeaders | ConvertTo-Json -Depth 5
```

管理员得到全部6种商品，其中商品5的 `active` 为false。本接口是只读查询，不支持修改商品。

让普通用户退出，再用同一Token访问：

```powershell
Invoke-RestMethod "$base/auth/logout" -Method Post -Headers $headers
Invoke-RestMethod "$base/auth/me" -Headers $headers
```

先返回 `Logged out`，随后返回 **401**，表示Token已经无效。重复退出也返回401。
退出只撤销当前这次登录，其他会话不受影响。账号被禁用时其Token不能使用；重新启用后，未过期且未撤销的Token仍可使用。

练习结束后也可以退出管理员：

```powershell
Invoke-RestMethod "$base/auth/logout" -Method Post -Headers $adminHeaders
```

## 5. 接口清单与观察点

| 方法与路径 | 身份 | 成功返回 |
|---|---|---|
| POST /api/v1/auth/login | 匿名 | 200；access_token、token_type、expires_in、user |
| GET /api/v1/auth/me | 有效Token | 200；id、username、role |
| POST /api/v1/auth/logout | 有效Token | 200；message |
| GET /api/v1/products | 匿名 | 200；items，在售商品按ID排序 |
| GET /api/v1/admin/products | 管理员 | 200；items，含下架商品 |

错误统一包含 `code`、`message`、`request_id`；422额外包含安全的字段说明，不回显密码或请求内容。401还带 `WWW-Authenticate: Bearer`。
响应头 `X-Request-ID` 可与服务窗口里的JSON日志对应。身份接口返回 `Cache-Control: no-store`。

在Swagger中先执行login，把返回的 `access_token` 复制到 **Authorize** 的BearerToken框即可；框内只填Token值，不额外加 `Bearer `。在Postman中选Authorization → Bearer Token，填同一个值。Postman集合将在第7阶段整理。

## 6. 实际验证与本次作业

```powershell
.\.venv\Scripts\python.exe scripts/check_stage2b.py
```

12组真实HTTP检查通过，详见 [执行说明](../reports/stage-2b/README.md) 和同目录verification.json。脚本自动启动临时服务，只操作临时SQLite，结束时清理会话、日志和进程。
第1阶段8组与数据库10项回归也已通过。迁移验证包括旧版本升级保留已修改的库存，以及会话外键、摘要唯一性和过期时间约束。

你的作业：亲自跑出“登录200 → 普通用户越权403 → 退出200 → 旧Token访问401”，各记一条输入、预期、实际结果，并用自己的话解释401与403。
自动检查通过不表示你已完成这个作业。订单归属隔离、MySQL、并发和业务页面还没验收。

身份练习后可以继续 [第3.1报价练习](07-quote.md)。第3.2订单存储已完成，见 [订单快照练习](08-order-storage.md)。开发下一步为第4.3管理员对账；下单与归属练习见 [第3.3说明](09-create-orders.md)。
