# 项目进度与接续说明

最后更新：2026-12-10（北京时间）。**技术 V1（第 0～8 阶段）已全部完成并验收**；当前仅剩用户本人按 `docs/17-demo-and-interview.md` 完成集中学习与动手补充练习。

## 当前结论

**第 0～8 阶段全部完成技术验收（SQLite + 真实 MySQL 8.4.9）**：
- 业务闭环（第 0～4 阶段）：身份、商品、报价、订单快照、原子扣库存、幂等下单、归属查询、取消、模拟支付、全额退款、事务审计与只读管理员对账；10 套 SQLite 脚本（`check_stage1.py` ～ `check_stage4c.py`）全部通过。
- 真实 MySQL 8.4.9（第 5 阶段）：`check_stage5_mysql.py` 9/9 组通过（迁移 `0007_mysql_collation`、`utf8mb4_bin`、触发器回滚、6 线程 InnoDB 并发、独立 `JOIN + GROUP BY` 对账）。
- 演示页面（第 6 阶段）：`check_stage6_ui.py` 3/3 组通过（`GET /` 同服务 HTML/CSS/JS 工作台）。
- 测试作品集（第 7 阶段）：`docs/16-test-cases.md`（R01～R10 矩阵 + 48 条用例）、`postman/`（7 文件夹集合与本地环境）、`tests/` 28 项 `pytest + requests + SQL` 自动化（SQLite `24 passed, 4 skipped`；MySQL 8.4.9 `28 passed, 0 failed, 0 skipped`），JUnit XML 证据见 `reports/stage-7/`。
- 求职交付（第 8 阶段）：`docs/17-demo-and-interview.md`（5 分钟演示脚本、简历项目草稿、15 道高频面试问答、个人集中学习清单）与最新交接包。
- 个人状态：**技术 V1 已交付，个人集中学习待完成**。

## 用户与合作范围

- 2027届、计科、大四上、接近零基础；每天可学习6小时以上，优先通用软件测试实习。
- 最终交付可如实写进简历的完整个人实践；区分AI辅助代码、本人修改、实际执行，不冒充企业经历。
- 用户担心额度，每轮只做一个阶段或明确子步骤，验证、更新进度与交接包后停止。
- 最新偏好（2026-11-16）：先把完整技术项目做完，再集中学习。讲解材料保存即可，不把练习或个人掌握当作继续开发的门槛。支付开始前剩余技术范围粗估6～10轮小阶段（已推进支付与退款），不是小时/额度保证，MySQL配置、页面验收与实际缺陷可能改变轮数。
- 仅本地开发，不公开发布、不建远程仓库、不接真实支付、不发送消息给他人。
- 用户只说“继续”时，从本文件下一步开始；不重复调研岗位或重写架构。

## 已完成与入口

- docs/01-需求与验收.md、02-系统架构.md、03-实施计划.md：规则与目标验收R01～R10。
- 第1阶段：FastAPI、health/OpenAPI、配置、request_id、JSON日志、统一错误。
- 第2阶段：SQLite/SQLAlchemy、Alembic、种子用户/商品、Argon2密码；随机Bearer Token仅存SHA256，24小时有效，单会话退出，角色校验。docs/05-database.md、06-auth-products.md。
- 第3.1：严格商品ID/数量输入，数据库现价、整数分、满减/运费、库存检查；报价不写订单、不占库存。docs/07-quote.md。
- 第3.2：orders/order_items，订单金额、名称与单价快照，组合唯一、外键和单行CHECK。docs/08-order-storage.md；sql/01-order-snapshots.sql。
- 第3.3：app/services/orders.py；同一事务重算价格、条件扣库存、保存订单/明细/创建审计，提交后才返回201。服务在认证读事务之后开始新事务，每次重试重新验证会话与角色。docs/09-create-orders.md。
- 第3.4：cancel_order在新事务重新认证，以pending条件更新决定是否释放库存；库存按历史数量累加，状态/库存/order_cancelled审计一起提交。重复cancelled返回200，不再返还。docs/10-cancel-orders.md。取消阶段无新增迁移/依赖。
- 第4.1：pay_order以pending条件更新控制支付与取消竞争，写唯一Payment与order_paid审计同事务；已paid验证并返回原流水。0005_payments新增支付表，SQLite对金额/时间有整数存储CHECK，22个固定依赖未变。docs/11-payments.md。
- 第4.2：refund_order先核对原支付，paid条件更新、按历史数量返库存、写唯一Refund与order_refunded审计同事务；重复refunded校验支付与退款后只读返回。库存返还与取消共用函数。0006_refunds新增退款表，原迁移未改，无新依赖；docs/12-refunds.md。
- 第4.3：GET /api/v1/admin/reconciliation，仅admin、no-store、拒绝query/body；支付/退款先按order_id各自GROUP BY再内存关联订单，保留无流水订单；返回状态统计、流水总额与净额、异常清单（10类固定类别，含订单ID、flow_id、期望/实际笔数金额）；只读不修复。契约与异常矩阵见docs/13-reconciliation.md；无新迁移、无新依赖。
- 第5阶段：接入真实 MySQL 8.4.9（`ORDERLAB_DATABASE_URL`、`PyMySQL==1.2.4`、`cryptography==51.0.1`），`0007_mysql_collation` 强化 `utf8mb4_bin` 大小写敏感与 `char_length` 约束，保留 `0001`～`0006` 不变；`is_db_busy` 支持 MySQL 1205/1213 锁重试；`reconciliation.py` 将 `Decimal` 显式转为 `int`；完成 9 组 MySQL 实测（含 6 线程 Barrier InnoDB 并发、触发器故障回滚与 `sql/02-mysql-reconciliation.sql` 独立 JOIN+GROUP BY 对账）。见 `docs/14-mysql.md`、`reports/stage-5/README.md`。
- 第6阶段：新增 `app/web/index.html`、`app/web/static/styles.css`、`app/web/static/app.js` 并由 `app/main.py` 托管于 `GET /` 与 `/static`；零新增依赖、零外网 CDN、Token 仅存 JS 内存、北京时间展示、防 XSS（无 `innerHTML`）、QA Request Inspector 面板。见 `docs/15-demo-ui.md`、`reports/stage-6/README.md`。
- 第7阶段：`docs/16-test-cases.md`（R01～R10 矩阵与 48 条用例）、`postman/` 集合与本地环境、`tests/` 28 项 `pytest + requests + SQL` 自动化、`reports/stage-7/junit-sqlite.xml`（24 passed, 4 skipped）与 `reports/stage-7/junit-mysql.xml`（28 passed）。新增并锁定 `pytest==9.2.0`、`requests==2.34.2`（共 34 个依赖，已同步刷新 `../runtime/wheels-win64-py312`）。
- 第8阶段：`docs/17-demo-and-interview.md`（5 分钟演示脚本、简历草稿、15 道面试问答、个人集中学习清单）与最新 `README.md` / 交接包。
- 时间均UTC Unix秒；种子仅补缺，不覆盖现有记录。Web启动不自动建表；每请求独立Session，结束关闭并回滚未完成事务。
- 身份/订单响应禁止缓存；输入错误不回显输入。SQLAlchemy隐藏绑定参数；成功创建/明细查询/取消/支付/退款日志带order_id；审计存实际首次成功变更的request_id。

## 当前接口与契约

| 方法/路径 | 规则 |
|---|---|
| GET /health | 匿名存活，不代表数据库就绪 |
| POST /api/v1/auth/login | 严格username/password；返回Token及用户 |
| GET /api/v1/auth/me | 有效Token的当前用户 |
| POST /api/v1/auth/logout | 撤销当前会话，再用或再次退出401 |
| GET /api/v1/products | 匿名在售列表，包含零库存 |
| GET /api/v1/admin/products | 管理员全部商品，含下架 |
| POST /api/v1/orders/quote | customer只读报价 |
| POST /api/v1/orders | customer，首201，成功请求重放200，键冲突409 |
| GET /api/v1/orders | customer自己的完整订单分页列表 |
| GET /api/v1/orders/{order_id} | customer自己的明细，别人/不存在同404 |
| GET /api/v1/admin/orders | admin全部订单分页列表 |
| GET /api/v1/admin/reconciliation | admin只读对账；无query/body，违规422；异常只报告不修复 |
| POST /api/v1/orders/{order_id}/cancel | customer自己的pending订单；重复cancelled200不再次释放库存 |
| POST /api/v1/orders/{order_id}/pay | customer自己的pending订单；200返回唯一模拟支付流水；重复paid返回原结果 |
| POST /api/v1/orders/{order_id}/refund | customer自己的paid订单；200全额退款并返库存；重复refunded返回原退款 |

创建body同报价；商品ID严格整数1～2147483647，数量1～99，1～20种不同商品；金额由服务端计算。原价1～1000000，满20000减2000一次，折后满9900免1000运费。无商品404，下架/库存不足409，非法输入或原价超限422。

Idempotency-Key只允许一个，ASCII字母/数字/下划线/连字符1～64，大小写敏感；同用户作用域。清单按商品ID排序后规范化JSON并SHA256；请求键/摘要不返回客户端。同键同清单先返回历史订单，不因现价/库存/上下架变化重新拒绝；同键不同清单409，不同用户同键独立；失败回滚不保留键。

订单字段：id,user_id,status,created_at,currency,items,subtotal_cents,discount_cents,shipping_cents,total_cents；items返回历史name/单价/数量/行金额，按商品ID升序。列表items,total,page,page_size，订单ID倒序。page默认1/最大1000000，page_size默认20/最大100；只接受规范正十进制串，拒绝前导零/符号/小数/重复/未知参数。order_id同格式，最大2147483647。

取消不需要Idempotency-Key且不使用它，不接受非空请求体或任何查询参数；违规422。取消保留金额/明细/创建时间，释放按历史数量，不受商品改价/下架影响。paid/refunded取消409；第3d用隔离状态夹具，第4a另验真实支付后的取消409。取消后原创建键重放返回原cancelled订单，不重新扣库存。存储非整数库存/数量、缺失明细或64位加法溢出按内部错误回滚；不伪造成功。

支付不接受非空请求体或查询参数，不需Idempotency-Key；返回id,order_id,amount_cents,created_at,currency。pending变paid并写唯一流水及order_paid审计，金额=订单total（含运费），不再次扣库存。重复paid验证并返回原流水，无写入；cancelled/refunded409。paid缺流水/金额不符/类型异常、pending已有冲突流水均不能伪成功。

退款接口严格ID、无body/query、不需且忽略Idempotency-Key；返回id,order_id,amount_cents,created_at,currency。paid→refunded前确认唯一原支付与应付一致；全额包含运费。按历史数量加当前库存，不依赖现价/上下架；状态、库存、唯一退款及order_refunded审计同事务。重复refunded确认支付/退款均匹配后返回原结果，不写库；pending/cancelled409。缺失/不符流水、非整数数量/库存、溢出及写入异常500回滚。退款后pay/cancel409，原创建键重放refunded不重新占库。

SQLite连接锁等待1秒；创建/取消/支付/退款对BUSY/LOCKED最多3次完整事务，回滚后短暂退避，耗尽503+Retry-After:1。认证或冲突重查中的锁错误由全局处理器映射503；非锁异常仍500。不可吞掉其他IntegrityError返回成功。MySQL实现与大小写排序规则尚待第5阶段验证。

普通用户student_a/student_b、管理员admin；公开教学密码见docs/05-database.md。禁用Token不可用；重启用后未过期/未撤销会话仍可用。

## 下一步：用户本人集中学习与求职演练

技术 V1 已全部完成，接下来由用户按 `docs/17-demo-and-interview.md` 第 4 节执行集中学习：
1. 通读 `docs/04`～`docs/16` 并用浏览器与 Postman 亲手走通全部流程。
2. 亲手补充至少 5 条测试用例、3 条 `pytest` 自动化测试与 1 条独立 SQL 核对脚本。
3. 完成两次 5 分钟模拟演示与 15 道高频面试题自测后，将简历草稿融入求职简历并开始投递。

## 新机器接手记录（2026-11-24）

- 解压目录 `G:/测试项目交接包/深圳小张-测试项目`；`tools/transfer.py verify` 161个文件与MANIFEST.sha256全部一致。
- 本机Python 3.12.3（`py -3.12`同）；`tools/bootstrap.py --verify` 离线重建.venv（22个wheel）、初始化0006数据库，九个阶段检查1/2a/2b/3a/3b/3c/3d/4a/4b依次通过（8/10/12/12/10/16/14/16/18组），摘要日志见 `../runtime/bootstrap-verify-2026-11-24.log`。
- 本轮运行改写 reports/stage-1、stage-2a、stage-2b 的日志与verification.json（脚本正常写入）；stage-3a及之后的verification.json本轮未覆写，仍为上轮文件；MANIFEST显示这些报告“已改变”属预期，不等于传输损坏。
- 业务代码、迁移与接口契约均未改动；对账、MySQL、页面仍未实现。

## 第5.1本机条件核对（2026-11-26）

- 证据：`which mysql mysqld mariadb docker` 均无；`Test-NetConnection 127.0.0.1 -Port 3306` 为 False；本机无 MySQL/MariaDB 二进制、服务或监听，Docker 未安装。
- 结论：真实MySQL验证条件不具备；5.2及之后未开始，未把未安装的MySQL写成已实现。
- 待用户拍板的选项：A) 本机安装 MySQL 8（winget/MSI 或绿色 zip，装前需用户确认）；B) Docker Desktop + MySQL 容器（需 WSL2，更重）；C) 借用云 MySQL（改变“仅本地开发”约定，需同步改需求表述）；D) 搁置 MySQL，先做第6阶段演示页面与第7阶段作品集的 SQLite 侧，MySQL 后补。
- 选项 D 不阻塞：第6阶段页面只依赖现有 FastAPI 接口，可在无 MySQL 时推进。

## 验证与限制

- check_stage1.py：8组HTTP/启动检查；check_stage2a.py：10组SQLite基础/迁移/种子/密码/约束/回滚检查，当前head0006。
- check_stage2b.py：12组真实身份/商品HTTP；check_stage3a.py：12组报价，80次报价独立全库前后快照无变化。
- check_stage3b.py：10组存储验证；本轮随head0006增加退款约束及0005↔0006旧数据保留测试，90次非法INSERT拒绝、2条SQL示例、10个临时目录清理。
- check_stage3c.py：16组真实订单HTTP+独立SQL；实际请求数量、并发结果与清理状态见reports/stage-3c/verification.json，准备登录/探测不计入业务请求数。
- check_stage3d.py：14组真实取消HTTP+独立SQL；第二项释放与取消审计故障回滚、库存精度/溢出保护、重复与并发、两类锁恢复、创建键重放等，实际计数与清理记录见reports/stage-3d/verification.json。
- check_stage4a.py：16组真实模拟支付HTTP与独立SQL，实际分组、请求、并发、回滚和清理记录见reports/stage-4a/verification.json。
- 本轮全新目录、新虚拟环境离线恢复通过：22个wheel安装、pip check、0006数据库初始化，以及1/2a/2b/3a/3b/3c/3d/4a/4b共9套检查，分别8/10/12/12/10/16/14/16/18组通过。57个源码/SQL/配置文件指纹见../runtime/rebuild-verification.json；完整日志见rebuild-latest.log。
- 本轮首次整包回归在第3c的临时库清理遇到WinError32，16组业务断言通过、服务已停止，但清理失败使整轮失败。证据保存在reports/stage-4b/rebuild-first-failure.json。3c及同类3d清理补垃圾回收、最多4次短重试，持续失败仍报错；修复后重新完成了上述9套回归，临时目录均清理。未确定文件占用者或连接泄漏根因。
- 上轮支付阶段首次离线回归也曾在第3a清理临时SQLite时遇到Windows占用；业务12组均通过。补有界清理后重新回归通过。历史失败保存在reports/stage-4a/rebuild-first-failure.json，不与本轮3c失败混淆。
- check_stage4b.py：退款18组真实HTTP/独立SQL，195次观测HTTP、40次退款200、101次全库不变核对。实际故障、重启、竞争、锁与清理证据见reports/stage-4b/verification.json。
- check_stage4c.py：对账14组真实HTTP/独立SQL，107次观测HTTP、3次全库不变核对；异常夹具仅限临时库，重复/孤儿流水夹具用独立重建库（DDL仅去掉payments/refunds唯一约束），正式库约束未改；证据见reports/stage-4c/verification.json。bootstrap --verify现串跑10套检查。
- 本轮为check_stage2b.py补有界临时目录清理（gc+最多4次短重试），与既往3c/3d的WinError32处理相同；业务断言不变仍12组。本轮十套回归首跑时2b业务全过但清理失败，修复后重跑通过；首跑失败不属于业务回退。
- check_stage5_mysql.py：真实 MySQL 8.4.9（`orderlab_test`）9组全面检查，涵盖清理保护、迁移与 `alembic check`、`utf8mb4_bin` 大小写与 `char_length`、CLI 脱敏、全链路 HTTP、触发器回滚、6 线程 Barrier 并发竞争、独立 JOIN+GROUP BY 对账与异常夹具、演示库隔离；证据见 `reports/stage-5/verification.json`。
- check_stage6_ui.py：同服务演示页面 3 组检查（静态路由与 OpenAPI 隔离、安全/离线/北京时间审计、端到端界面 API 闭环）；证据见 `reports/stage-6/verification.json`。
- 0007_mysql_collation 已完成对 `data/orderlab.sqlite3` 与 MySQL `orderlab_demo` 升级（3 用户、6 商品、0 订单/流水）；本机独立 MySQL 8.4.9 安装于 `%LOCALAPPDATA%\orderlab-mysql`（不进压缩包），可用 `scripts/mysql-local.ps1` 启停。
- 未验收：用户本人集中学习、Postman 桌面端手工 Runner 跑一遍、生产高负载与 V2 扩展（部分退款/超时自动取消）。
- SQLite类型宽松，数据库单行约束不保证跨行汇总/折扣门槛；接口严格校验与业务事务不可省。历史快照不防管理员直接SQL改写。
- 用户当前不需要做作业；docs/04～12保留给项目完成后集中学习。个人掌握尚未确认，不阻塞技术开发。

## 环境、迁移与历史资料

- 正式项目E:/深圳小张/order-quality-lab；搬家后以实际解压目录为准。
- .venv/Scripts/python.exe，Python 3.12.3；34 个固定依赖（含 PyMySQL==1.2.4、cryptography==51.0.1、pytest==9.2.0、requests==2.34.2），`requirements.txt` 与 `runtime/wheels-win64-py312` 已同步刷新。
- 本机 MySQL 8.4.9 已安装于 `%LOCALAPPDATA%\orderlab-mysql`（独立于交接包），可用 `scripts/mysql-local.ps1` 启停。
- .venv不可搬家。随包Windows x64/Python3.12的22个wheel不含解释器，新电脑先准备Python3.12，再运行tools/bootstrap.py --verify，可复跑九个阶段脚本。
- 正式代码、文档、岗位截图、旧练习与归档均在上级目录；带走最新测试项目交接包.zip，先读交接说明.md与接续提示词.txt。
- data/orderlab.sqlite3进包作演示快照，打包前停止会写数据库的程序；本机新目录演练不等于另一实体电脑验证。
- qa-intern-starter为旧标准库教学练习，15项通过、教学故障4项失败（3类故障）不能混用到正式项目。archive只用于追溯，C盘旧副本不再开发。

## 新聊天接续

> Order Quality Lab 技术 V1（第 0～8 阶段）已全部完成验收。下一步请协助用户本人进行集中学习、代码/SQL 讲解、新增个人测试练习与面试模拟（先读 `order-quality-lab/docs/17-demo-and-interview.md` 与 `STATUS.md`）。
