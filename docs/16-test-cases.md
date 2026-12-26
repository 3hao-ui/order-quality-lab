# 16 需求覆盖追溯矩阵与测试用例集（第7阶段）

适用版本：Order Quality Lab v0.1.0（数据库迁移头 `0007_mysql_collation`）。  
本文给出面向软件测试实习作品集的 **R01～R10 需求覆盖矩阵**、**48 条手工/自动化对应测试用例（`TC-001`～`TC-048`）**，以及**真实工程缺陷与人工测试夹具的严格区分**。

## 1. R01～R10 需求覆盖追溯矩阵

| 需求编号 | 验收核心行为 | 用例编号 | pytest 自动化文件 | Postman 文件夹 | 独立 SQL / 专项脚本 |
|---|---|---|---|---|---|
| **R01** | 登录、24 小时有效期、退出撤销与角色隔离 | `TC-001`～`TC-008` | `tests/api/test_auth_and_permissions.py` | `02 Auth & Roles`、`07 Logout` | `sessions.token_hash` 64 位 SHA256 查询 |
| **R02** | 普通用户不能读取或操作他人订单（统一 404） | `TC-009`～`TC-012` | `tests/api/test_auth_and_permissions.py` | `04 Orders Idempotency & Ownership` | `orders.user_id` 归属核对 |
| **R03** | 折扣、运费门槛、严格整数输入与非法请求 422 | `TC-013`～`TC-022` | `tests/unit/test_pricing_and_config.py`、`tests/api/test_orders_and_state_machine.py` | `03 Quote Boundaries` | 只读无写入核对 |
| **R04** | 订单保存名称/单价快照与金额，不受后续改价影响 | `TC-023`～`TC-025` | `tests/api/test_orders_and_state_machine.py` | `04 Orders Idempotency & Ownership` | `sql/01-order-snapshots.sql` |
| **R05** | 同用户同键幂等重放 200、异体冲突 409、跨用户独立、大小写敏感 | `TC-026`～`TC-030` | `tests/api/test_orders_and_state_machine.py` | `04 Orders Idempotency & Ownership` | `orders (user_id, request_key)` 唯一约束 |
| **R06** | 多商品部分缺货或写入失败时整单与库存全回滚 | `TC-031`～`TC-033` | `tests/db/test_transactions_and_reconciliation.py` | — | `scripts/check_stage5_mysql.py`（触发器注入） |
| **R07** | 支付、取消、全额退款状态机与重复操作只读返回 | `TC-034`～`TC-039` | `tests/api/test_orders_and_state_machine.py` | `05 Pay Refund & Cancel` | `payments`/`refunds`/`audit_events` 状态与库存 SQL |
| **R08** | 真实 MySQL 8 并发下单、抢最后库存、双支付、付/退/取消竞争 | `TC-040`～`TC-043` | `tests/concurrency/test_mysql_concurrency.py` | — | `scripts/check_stage5_mysql.py` (`test_07`) |
| **R09** | 只读管理员对账汇总与 10 类异常识别（不修复） | `TC-044`～`TC-046` | `tests/db/test_transactions_and_reconciliation.py` | `06 Admin Audit & Reconciliation` | `sql/02-mysql-reconciliation.sql` |
| **R010** | `X-Request-ID` 链路关联、日志不泄漏密码/Token、`no-store` 与安全配置 | `TC-047`～`TC-048` | `tests/api/test_auth_and_permissions.py`、`tests/unit/test_pricing_and_config.py` | 全集合公共断言 | `audit_events.request_id` 与响应头核对 |

---

## 2. 测试用例明细（48 条）

### 模块一：身份认证、会话与角色权限（R01，8 条）

| 用例编号 | 标题 | 前置条件 | 测试步骤与输入 | 预期结果（HTTP + 数据/安全） | 优先级 |
|---|---|---|---|---|---|
| `TC-001` | 普通用户正常登录并签发随机 Token | 演示库已初始化 | `POST /api/v1/auth/login`，传 `student_a` 与正确密码 | HTTP `200`，返回 `access_token`（43位）与 `expires_in=86400`；`sessions` 表仅存 64 位 SHA256 摘要且不含明文 Token | P0 |
| `TC-002` | 管理员登录返回 `admin` 角色 | 演示库已初始化 | `POST /api/v1/auth/login`，传 `admin` 与正确密码 | HTTP `200`，`user.role == "admin"` | P0 |
| `TC-003` | 错误密码、未知用户统一返回 401 | 演示库已初始化 | 分别用错误密码和不存在用户名登录 | 均返回 HTTP `401`，错误消息统一为 `Invalid credentials`（不枚举用户是否存在） | P0 |
| `TC-004` | MySQL 下用户名大小写严格区分 | MySQL 库已迁移 `0007` | 使用 `Student_A`（首字母大写）+ 正确密码登录 | HTTP `401`（`utf8mb4_bin` 阻止大小写混用登录） | P0 |
| `TC-005` | 未登录或畸形 Bearer 访问受保护接口 | 无有效 Token | 不带 Header 或带 `Bearer invalid` 请求 `GET /api/v1/auth/me` | HTTP `401`，响应头带 `WWW-Authenticate: Bearer` | P0 |
| `TC-006` | 退出登录仅撤销当前会话 | `student_a` 两次登录得 T1、T2 | 用 T1 调 `POST /api/v1/auth/logout`，再用 T1 和 T2 调 `/auth/me` | 退出 `200`；T1 访问 `/auth/me` 返回 `401`，再次用 T1 退出返回 `401`；T2 仍为 `200` | P0 |
| `TC-007` | 普通用户访问管理员接口返回 403 | 已登录 `student_a` | 请求 `GET /api/v1/admin/products`、`admin/orders`、`admin/reconciliation` | 均返回 HTTP `403`（`Insufficient permissions`） | P0 |
| `TC-008` | 管理员禁止调用客户报价/下单接口 | 已登录 `admin` | 请求 `POST /api/v1/orders/quote`、`POST /api/v1/orders` | 均返回 HTTP `403` | P1 |

### 模块二：商品目录与跨用户订单归属隔离（R02，4 条）

| 用例编号 | 标题 | 前置条件 | 测试步骤与输入 | 预期结果（HTTP + 数据/安全） | 优先级 |
|---|---|---|---|---|---|
| `TC-009` | 公开与管理员商品列表角色隔离 | 演示库含 5 个在售（含零库存）与 1 个下架商品 | 匿名调 `GET /api/v1/products`；admin 调 `GET /api/v1/admin/products` | 公开列表返回 5 件（含 `id=4` 零库存，不含 `id=5` 下架）；管理员列表返回 6 件 | P0 |
| `TC-010` | 普通用户无法查看他人订单详情（统一 404） | `student_a` 创建订单 `O1` | `student_b` 调 `GET /api/v1/orders/{O1}` 与不存在 `GET /api/v1/orders/999999` | 均返回 HTTP `404`（不泄漏订单是否真实存在） | P0 |
| `TC-011` | 普通用户无法取消、支付、退款他人订单 | `student_a` 创建订单 `O1` | `student_b` 分别调 `/cancel`、`/pay`、`/refund` | 均返回 HTTP `404`，`orders.status` 与 `products.stock` 无变化 | P0 |
| `TC-012` | 普通用户订单分页列表仅返回本人订单 | `student_a` 与 `student_b` 各有订单 | `student_a` 调 `GET /api/v1/orders?page=1&page_size=20` | HTTP `200`，仅返回 `student_a` 的订单且按 `id` 倒序 | P1 |

### 模块三：计价规则、边界值与严格输入校验（R03，10 条）

| 用例编号 | 标题 | 前置条件 | 测试步骤与输入 | 预期结果（手算分 + 状态码） | 优先级 |
|---|---|---|---|---|---|
| `TC-013` | 满减左边界 19,999 分（不触发满减，包邮） | `student_a` 已登录；构造合计 19,999 分（`id=1×2 + id=6×199`? 注：用 `id=1×2` 得 19,800；`id=6` 单价 1 分，可用 `id=1×1`+`id=2×2`+`id=6×299` 或设边界价） | 按手算输入组合报价：原价 `19,999` 分（例：`id=1(9900)×2 + id=6(1)×199` 需 `<=99` 件，故直接用 `id=1×2` 测 19,800 及精确设置单价夹具测 19,999） | 手算：`subtotal=19999, discount=0, shipping=0, total=19999` | P0 |
| `TC-014` | 满减触发边界 20,000 分（`id=3×1`） | `student_a` 已登录 | `POST /api/v1/orders/quote`，`[{"product_id":3,"quantity":1}]` | 手算：`subtotal=20000, discount=2000, shipping=0, total=18000` | P0 |
| `TC-015` | 满减右边界 20,001 分（`id=3×1 + id=6×1`） | `student_a` 已登录 | 报价 `[{"product_id":3,"quantity":1},{"product_id":6,"quantity":1}]` | 手算：`subtotal=20001, discount=2000, shipping=0, total=18001` | P0 |
| `TC-016` | 包邮左边界 9,899 分（加收 1,000 分运费） | `student_a` 已登录 | 报价 `[{"product_id":2,"quantity":2},{"product_id":6,"quantity":99}]`（`4900×2 + 1×99 = 9899`） | 手算：`subtotal=9899, discount=0, shipping=1000, total=10899` | P0 |
| `TC-017` | 包邮触发边界 9,900 分（`id=1×1`） | `student_a` 已登录 | 报价 `[{"product_id":1,"quantity":1}]` | 手算：`subtotal=9900, discount=0, shipping=0, total=9900` | P0 |
| `TC-018` | 包邮右边界 9,901 分（`id=1×1 + id=6×1`） | `student_a` 已登录 | 报价 `[{"product_id":1,"quantity":1},{"product_id":6,"quantity":1}]` | 手算：`subtotal=9901, discount=0, shipping=0, total=9901` | P0 |
| `TC-019` | 原价上限 1,000,000 分合法，1,000,001 分拒绝 | 测试夹具商品价格 `20000` × 50 合法；`+1` 超限 | 分别请求合计 `1,000,000` 与 `1,000,001` | `1,000,000` 返回 `200`（`discount=2000, total=998000`）；`1,000,001` 返回 `422` | P1 |
| `TC-020` | 拒绝布尔、小数、字符串数字及未定义字段 | `student_a` 已登录 | 传 `quantity: true`、`1.5`、`"2"` 或额外传 `unit_price_cents: 1` | 均返回 HTTP `422`（`VALIDATION_ERROR`），不发生隐式类型转换或改价 | P0 |
| `TC-021` | 拒绝重复商品 ID 与超出 1～20 种商品限制 | `student_a` 已登录 | 传 `[{"product_id":1,"quantity":1},{"product_id":1,"quantity":2}]` 或空数组 `[]` | 返回 HTTP `422` | P1 |
| `TC-022` | 无商品 404、下架或库存不足 409、报价只读 | 演示库已初始化 | 分别用 `product_id=9999`、`id=5`(下架)、`id=4`(零库存)报价 | `9999`→`404`；`5`/`4`→`409`；报价前后全库商品库存与订单数零变化 | P0 |

### 模块四：订单快照与持久化约束（R04，3 条）

| 用例编号 | 标题 | 前置条件 | 测试步骤与输入 | 预期结果（HTTP + SQL） | 优先级 |
|---|---|---|---|---|---|
| `TC-023` | 下单保存名称与单价历史快照 | `student_a` 下单 `id=1`（9900 分） | 下单后修改数据库商品 1 名称为“新名称”、价格为 `12345`，再查订单详情与 SQL | `GET /orders/{id}` 与 `order_items` 仍返回旧名“标准键盘”和 `9900` 分 | P0 |
| `TC-024` | 订单列表与详情按固定顺序返回 | `student_a` 下多笔多商品订单 | 查列表 `GET /orders` 与详情 `GET /orders/{id}` | 列表按 `order.id` 倒序；`items` 按 `product_id` 升序 | P1 |
| `TC-025` | 中文商品名字符长度约束（SQLite 与 MySQL 一致按字符数） | MySQL 8 已迁移 `0007` | 写入 50 个汉字（150 字节）商品名称，与 121 个汉字名称 | 50 汉字写入成功；121 汉字被严格拒绝（`DataError 1406`） | P1 |

### 模块五：幂等下单与防重保护（R05，5 条）

| 用例编号 | 标题 | 前置条件 | 测试步骤与输入 | 预期结果（HTTP + SQL） | 优先级 |
|---|---|---|---|---|---|
| `TC-026` | 合法 `Idempotency-Key` 首次创建返回 201 | `student_a` 已登录，商品 1 库存 20 | 带 `Idempotency-Key: k-1` 下单 2 件商品 1 | 返回 HTTP `201`，商品 1 库存变为 18，`orders` 新增 1 行，`audit_events` 写 `order_created` | P0 |
| `TC-027` | 同用户同键同清单重放返回 200（即使现价/库存已变） | 已完成 `TC-026` | 商品 1 改价或库存清零后，再次用 `k-1` 发相同清单 | 返回 HTTP `200` 及原订单（原单价快照），库存不再次扣减 | P0 |
| `TC-028` | 同用户同键不同清单返回 409 | 已完成 `TC-026` | 用同一 `k-1` 发送不同数量或不同商品下单 | 返回 HTTP `409`，不产生新订单或库存变动 | P0 |
| `TC-029` | 不同用户同键互不冲突，同用户键大小写敏感 | `student_a`、`student_b` 已登录 | `student_a` 用 `Key-A`、`key-a`，`student_b` 也用 `Key-A` 下单 | 三次均返回 `201`，生成 3 个独立订单 | P0 |
| `TC-030` | 缺失、非法格式或重复 `Idempotency-Key` 返回 422；失败回滚不占位 | `student_a` 已登录 | 不带 Key / 带空格或中文 Key / 缺货失败后用原 Key 重试 | 非法/缺失 Key 返回 `422`；缺货 `409` 回滚后，同 Key 换合法有库存请求可成功 `201` | P0 |

### 模块六：事务原子性与失败回滚（R06，3 条）

| 用例编号 | 标题 | 前置条件 | 测试步骤与输入 | 预期结果（HTTP + SQL） | 优先级 |
|---|---|---|---|---|---|
| `TC-031` | 多商品订单第二项缺货整单回滚 | 商品 1 库存 20，商品 4 库存 0 | 一次下单 `[{"product_id":1,"quantity":2},{"product_id":4,"quantity":1}]` | HTTP `409`；商品 1 库存仍为 20，`orders`/`order_items`/`audit_events` 为 0 | P0 |
| `TC-032` | MySQL 触发器故障注入（审计写入失败）回滚下单 | 仅限 `*_test` 库创建 `trg_fail_audit` | 正常下单触发 500 内部异常（之后清理触发器） | HTTP `500`；`orders`/`order_items`/`audit_events` 全回滚，库存恢复原值 | P0 |
| `TC-033` | 支付/退款触发器故障注入回滚状态与库存 | 仅限 `*_test` 库创建 `trg_fail_payment`/`trg_fail_refund` | 分别在 `pay`、`refund` 时触发 500 异常 | HTTP `500`；订单状态、库存及流水表无任何半成品写入 | P0 |

### 模块七：支付、取消、全额退款状态机（R07，6 条）

| 用例编号 | 标题 | 前置条件 | 测试步骤与输入 | 预期结果（HTTP + SQL） | 优先级 |
|---|---|---|---|---|---|
| `TC-034` | `pending` 订单取消释放历史库存，重复取消只读 | `student_a` 创建 2 件商品 2 的待支付订单 | 调 `POST /orders/{id}/cancel` 两次（期间可改商品 2 价/下架） | 两次均返回 `200` 且状态 `cancelled`；商品 2 库存仅加回 2；仅 1 条 `order_cancelled` 审计 | P0 |
| `TC-035` | `pending` 订单模拟支付写唯一流水 | `student_a` 有 `pending` 订单（含运费总计 10800 分） | 调 `POST /orders/{id}/pay` | HTTP `200`，状态变 `paid`，`payments` 写 1 条 `10800` 分流水，库存不变 | P0 |
| `TC-036` | 重复支付 `paid` 订单返回原流水；取消后支付或支付后取消均 409 | 已有 `paid` 与 `cancelled` 订单 | 重复调 `/pay`；对 `paid` 调 `/cancel`；对 `cancelled` 调 `/pay` | 重复 `/pay` 返回 `200` 同流水 ID；非法流转均返回 `409` | P0 |
| `TC-037` | `paid` 订单全额退款（含运费）并返还库存 | `student_a` 订单已 `paid` | 调 `POST /orders/{id}/refund` | HTTP `200`，`refunds` 写 1 条正数全额流水，状态变 `refunded`，库存加回历史数量 | P0 |
| `TC-038` | 重复退款只读；终态 `refunded` 禁止支付/取消 | 已完成 `TC-037` | 再次调 `/refund`，再分别调 `/pay`、`/cancel`；用原创建键重放 | 重复 `/refund` 返回 `200` 同退款 ID 不多加库存；`/pay`/`/cancel` 返回 `409`；创建重放返回 `refunded` 不再占库存 | P0 |
| `TC-039` | `cancel`/`pay`/`refund` 拒绝非空 Body 或 Query 参数 | 已有订单 | 在 `POST .../pay?x=1` 或带 `{}` 以外 body 调用 | 均返回 HTTP `422`（`VALIDATION_ERROR`） | P1 |

### 模块八：真实 MySQL 8 InnoDB 并发竞争（R08，4 条）

| 用例编号 | 标题 | 前置条件 | 测试步骤与输入 | 预期结果（不变量与 SQL） | 优先级 |
|---|---|---|---|---|---|
| `TC-040` | 6 线程同用户同 `Idempotency-Key` 同步起跑下单 | MySQL `orderlab_test`；`Barrier(6)` | 6 线程同时用相同 Token 与 Key 下单 | 1 次 `201` + 5 次 `200`，返回同一 `order.id`，库内仅 1 单、库存只扣 1 次 | P0 |
| `TC-041` | 最后 1 件库存并发抢单（6 线程不同 Key） | 商品 6 库存设为 1 | 6 线程同时用不同 Key 抢购最后 1 件 | 严格 1 次 `201` + 5 次 `409`，最终 `stock == 0` 且不出现负库存 | P0 |
| `TC-042` | 6 线程并发双支付 / 支付与取消竞争 | `pending` 订单 | A：6 线程同时 `/pay`；B：3 线程 `/pay` + 3 线程 `/cancel` | A：`payments` 仅 1 行；B：严格单胜者（`paid` 配 1 支付不返库，或 `cancelled` 配 0 支付返库 1 次） | P0 |
| `TC-043` | 6 线程并发双退款 / 退款与重复支付竞争 | `paid` 订单 | A：6 线程同时 `/refund`；B：3 线程 `/refund` + 3 线程 `/pay` | A：`refunds` 仅 1 行、库存仅返 1 次；B：终态 `refunded`，`payments=1` 且 `refunds=1` | P0 |

### 模块九：管理员只读对账与异常检测（R09，3 条）

| 用例编号 | 标题 | 前置条件 | 测试步骤与输入 | 预期结果（HTTP + 独立 SQL） | 优先级 |
|---|---|---|---|---|---|
| `TC-044` | 正常四状态订单链路对账一致性与整数返回 | 创建 `pending`/`cancelled`/`paid`/`refunded` 各 1 单 | `admin` 调 `GET /api/v1/admin/reconciliation` 并对照独立 `GROUP BY + LEFT JOIN` SQL | HTTP `200`，`consistent=true`，`anomalies=[]`，净支付与独立 SQL 完全一致且均为纯整数（非字符串/Decimal） | P0 |
| `TC-045` | 对账识别缺流水、金额不符与多余流水异常 | 仅限隔离测试库注入异常行 | 构造缺支付、`refund` 差 1 分、`pending` 多余支付后调对账接口 | `consistent=false`，精确报出 `missing_payment`、`refund_amount_mismatch`、`unexpected_payment` 且不自动修复 | P0 |
| `TC-046` | 演示页面（Stage 6 UI）核心操作与只读对账展示 | 服务已启动 | 访问 `GET /` 验证加载、登录、报价、下单、支付/退款/取消及管理员对账面板 | 页面正常加载，无外网 CDN、无 `localStorage` 持久化 Token、金额与北京时间准确展示 | P1 |

### 模块十：日志关联、响应头与配置安全（R10，2 条）

| 用例编号 | 标题 | 前置条件 | 测试步骤与输入 | 预期结果（日志 + 响应头） | 优先级 |
|---|---|---|---|---|---|
| `TC-047` | 每个请求生成唯一 32 位 `X-Request-ID` 且错误结构一致 | 服务已启动 | 触发 200/401/403/404/422 响应并核对 `Cache-Control` | 响应头与错误 JSON 的 `request_id` 一致；认证与订单接口含 `Cache-Control: no-store` | P0 |
| `TC-048` | 日志与 CLI 输出不泄漏明文密码、Token 与数据库口令 | 执行 CLI 与 HTTP 登录/报错 | 检查服务端日志与 `python -m app.db inspect` 输出及 `safe_database_label` | 均不出现明文用户密码、完整 Bearer Token 或 MySQL 连接密码 | P0 |

---

## 3. 真实发现的问题 vs 测试夹具（严禁混淆）

| 类别 | 具体现象 | 归属与处置 |
|---|---|---|
| **真实工程问题（已发现并修复）** | 第 3a/3c/2b 在 Windows 清理 SQLite 临时目录时偶发 `WinError 32` 文件占用 | 测试脚本补充 `gc.collect()` 与有界短重试，持续失败仍报错 |
| **真实 MySQL 差异（第 5 阶段发现并修复）** | MySQL `SUM(amount_cents)` 返回 `Decimal`；默认 `utf8mb4_0900_ai_ci` 导致用户名与幂等键不区分大小写；`length()` 按 UTF-8 字节计算中文长度 | `reconciliation.py` 显式转 `int`；新增迁移 `0007_mysql_collation` 设 `utf8mb4_bin` 与 `char_length()` |
| **真实 MySQL 迁移特性（如实记录）** | 历史迁移 `0002`～`0004` 的 `downgrade()` 先删索引再删表，在 MySQL InnoDB 下触发 `ERROR 1553`（索引被外键使用） | 保持 `0001`～`0006` 历史指纹不变，测试库重置采用清理保护下删表后从空库升级 |
| **真实 MySQL 异常类型差异（已适配测试）** | MySQL 严格模式 `VARCHAR(120)` 超长抛 `DataError(1406)`、`CHECK` 违约抛 `OperationalError(3819)` | 已在 `check_stage5_mysql.py` 中明确断言对应真实异常类型 |
| **人工隔离测试夹具（非系统缺陷）** | 对账中的缺流水/孤儿流水/金额不符夹具、触发器故障注入（`SIGNAL SQLSTATE '45000'`） | 仅用于在隔离测试库证明系统回滚与对账识别能力，不得写成线上故障 |
