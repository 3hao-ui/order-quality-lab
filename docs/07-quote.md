# 第3.1：报价、满减与金额边界

现在可以通过 `POST /api/v1/orders/quote` 计算购物清单金额。只有普通用户可以报价；匿名返回401，管理员返回403。
报价不会创建订单、保存订单快照或扣减库存。后续真正下单时会重新读取价格和校验库存。

## 1. 启动并登录

第一个PowerShell窗口进入正式项目目录，执行：

```powershell
$env:PYTHONUTF8='1'
.\.venv\Scripts\python.exe -m app.db init
.\.venv\Scripts\python.exe -m app
```

当前电脑目录为 `E:\深圳小张\order-quality-lab`，换电脑使用实际解压位置。保持服务窗口运行，在第二个PowerShell窗口登录：

```powershell
$base = 'http://127.0.0.1:8765/api/v1'
$body = '{"username":"student_a","password":"Study-A-2027!"}'
$login = Invoke-RestMethod "$base/auth/login" -Method Post -ContentType 'application/json' -Body $body
$headers = @{ Authorization = "Bearer $($login.access_token)" }
```

身份与401/403的详细练习见 [登录与权限](06-auth-products.md)。

## 2. 报价示例：200元的硬盘

```powershell
$quoteBody = '{"items":[{"product_id":3,"quantity":1}]}'
Invoke-RestMethod "$base/orders/quote" -Method Post -Headers $headers -ContentType 'application/json' -Body $quoteBody | ConvertTo-Json -Depth 5
```

在未修改的演示数据中，关键结果应为：

```json
{
  "currency": "CNY",
  "items": [
    {"product_id": 3, "name": "便携硬盘", "unit_price_cents": 20000, "quantity": 1, "line_total_cents": 20000}
  ],
  "subtotal_cents": 20000,
  "discount_cents": 2000,
  "shipping_cents": 0,
  "total_cents": 18000
}
```

20000分就是200元。原价达到200元，减20元；折后180元达到99元，免运费，所以应付180元。
`unit_price_cents`是单价，`line_total_cents`是某一种商品的金额，`subtotal_cents`是全部商品的原价合计。
多种商品按product_id升序返回，即使请求顺序不同也方便比较。响应头中的X-Request-ID可以对应服务日志。

## 3. 输入规则与错误

| 场景 | 结果 |
|---|---|
| 未登录、Token失效 | 401 |
| 管理员报价 | 403 |
| 商品不存在，且ID在合法范围内 | 404 |
| 商品下架，或者数量超过库存 | 409 |
| 缺字段、额外字段、错误类型、重复ID、数量/清单超范围 | 422；VALIDATION_ERROR，包含fields |
| 原价合计超过1000000分 | 422；HTTP_422，业务金额错误 |

- 请求只能包含items，每项只能有product_id和quantity。客户端不能指定价格、优惠、运费或总额。
- items必须有1～20种不同商品；quantity必须是1～99的整数。
- product_id为1～2147483647的整数，这是本接口约定的正有符号32位整数范围。范围外返回422，不送进数据库查询。
- `true`、`1.0`、`"1"`都不作为整数1接受；重复ID不自动合并。
- 商品错误按ID升序检查，遇到第一个错误即返回。所有商品校验通过后检查原价合计上限。
- 错误统一含code、message、request_id；字段错误额外含fields，不回显原始输入值。

例如把请求改成下面这样，会返回422，因为价格应由服务端决定：

```json
{"items":[{"product_id":3,"quantity":1,"unit_price_cents":1}]}
```

## 4. 如何独立计算预期

顺序固定：原价合计 → 判断是否减2000分 → 根据折后金额判断运费 → 应付合计。
满减只减一次，不是每满200元都减20元。

| 原价合计（分） | 优惠（分） | 运费（分） | 应付（分） |
|---:|---:|---:|---:|
| 1 | 0 | 1000 | 1001 |
| 9899 | 0 | 1000 | 10899 |
| 9900 | 0 | 0 | 9900 |
| 9901 | 0 | 0 | 9901 |
| 19999 | 0 | 0 | 19999 |
| 20000 | 2000 | 0 | 18000 |
| 20001 | 2000 | 0 | 18001 |
| 1000000 | 2000 | 0 | 998000 |
| 1000001 | — | — | 422，拒绝报价 |

这些数字按需求手算，自动检查使用固定的预期值，不再调用计价函数来算“正确答案”。
边界数据只在测试临时库构造，不改你的演示商品。SQL测试还会核对每次成功和失败报价前后的数据库内容一致。

## 5. 练习与验证

先使用原始演示数据手算，再调用接口核对：

1. 鼠标一件（商品2）：4900分原价，需要1000分运费，应付5900分。
2. 键盘一件（商品1）：9900分，免运费，应付9900分。
3. 硬盘一件（商品3）：20000分，优惠2000分，应付18000分。
4. 键盘一件加鼠标一件：原价14800分，应付14800分。

自行增加一个失败用例，例如商品4缺货，记录输入、预期409和实际返回；再观察商品库存没有变化。
思考：为什么19999分应付19999分，而20000分反而只付18000分？为什么只检查HTTP200还不够？

自动验证命令（在项目目录执行）：

```powershell
.\.venv\Scripts\python.exe scripts/check_stage3a.py
```

真实结果见 `reports/stage-3a/verification.json`。脚本使用独立临时数据库和服务进程，结束后自动清理，不依赖你先启动演示服务。

练习结束可以退出：

```powershell
Invoke-RestMethod "$base/auth/logout" -Method Post -Headers $headers
```

第3.2订单表和商品快照已完成，见 [订单存储练习](08-order-storage.md)。第3.3下单与归属查询已开放，见 [下单练习](09-create-orders.md)。取消已实现，见 [第3.4说明](10-cancel-orders.md)；[第4.1模拟支付](11-payments.md)已实现，[第4.2全额退款](12-refunds.md)已实现，开发下一步为第4.3管理员对账。
