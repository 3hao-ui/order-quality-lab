# 第2.1～2.2步：数据库、迁移与初始数据

已完成并验证：SQLite文件、用户与商品两张业务表、Alembic迁移、初始化数据、密码哈希。
登录、Token和商品HTTP接口已在后续第2.3步实现，见 [接口操作说明](06-auth-products.md)。本页保留数据库基础练习。

## 1. 先运行这两个命令

在正式项目目录打开PowerShell。旧电脑路径为 `E:\深圳小张\order-quality-lab`；换电脑后使用实际解压位置。

```powershell
$env:PYTHONUTF8='1'
.\.venv\Scripts\python.exe -m app.db init
.\.venv\Scripts\python.exe -m app.db inspect
```

`init` 先把数据库结构升级到最新版本，再补齐缺失的演示记录。第一次通常显示 `users_created: 3`、`products_created: 6`。交接包已带有演示数据库，因此再次运行显示两个0是正常结果。

`inspect` 显示数据库位置、结构版本、用户与商品。当前版本为 `0006_refunds`（0002增加会话表，0003增加订单与明细表，0004增加审计表，0005增加支付表，0006增加退款表），共3名用户、6种商品。它不显示密码及密码哈希。

| 命令 | 用途 |
|---|---|
| `python -m app.db init` | 升级结构并补齐演示数据；不会重置已有数据 |
| `python -m app.db upgrade` | 只升级表结构 |
| `python -m app.db seed` | 只补齐缺失演示记录，需先有表结构 |
| `python -m app.db inspect` | 查看当前数据，不修改业务记录 |

上表中的 `python` 在本项目应替换为 `.\.venv\Scripts\python.exe`。

## 2. 数据在哪里

默认文件是项目内的 `data/orderlab.sqlite3`，不用单独安装数据库服务器。
用户表 `users` 保存用户名、密码哈希、角色和启用状态；商品表 `products` 保存名称、价格、库存和上下架状态。
`alembic_version` 是迁移工具的版本记录表，不属于业务表。

可选配置：

```powershell
$env:ORDERLAB_DB_PATH='data/my-practice.sqlite3'
.\.venv\Scripts\python.exe -m app.db init
.\.venv\Scripts\python.exe -m app.db inspect
Remove-Item Env:ORDERLAB_DB_PATH
```

相对路径始终相对于正式项目目录，不依赖你从哪个目录启动命令。最后一行只是移除本窗口的环境变量，不删除数据库。
读取 `.env.example` 不会自动加载配置；本阶段通过环境变量配置。

## 3. 演示数据

这些是公开的本地教学账号。密码只用于学习环境；数据库保存Argon2加盐哈希，种子脚本保留公开的初始密码以便复现。

| 用户名 | 初始密码 | 角色 |
|---|---|---|
| student_a | Study-A-2027! | customer |
| student_b | Study-B-2027! | customer |
| admin | Study-Admin-2027! | admin |

这些用户现在可以通过登录接口使用，步骤见 [第2阶段接口练习](06-auth-products.md)。

| ID | 商品 | 价格（分） | 库存 | 上架 |
|---|---|---:|---:|---|
| 1 | 标准键盘 | 9900 | 20 | 是 |
| 2 | 无线鼠标 | 4900 | 30 | 是 |
| 3 | 便携硬盘 | 20000 | 10 | 是 |
| 4 | 缺货演示商品 | 100 | 0 | 是 |
| 5 | 下架演示商品 | 1999 | 5 | 否 |
| 6 | 边界测试配件 | 1 | 1000 | 是 |

金额以分存储，例如9900分等于99元。缺货、下架和低价商品留给后续异常与边界测试。
用户按用户名、商品按固定ID判断是否已存在。种子操作只补缺，不纠正或覆盖现有记录；它不是“恢复出厂设置”。

## 4. 三个需要理解的概念

- **迁移**：把“创建哪些表、哪些字段和约束”保存成有版本的代码。新环境和旧环境都能按顺序升级。文件在 `migrations/versions/0001_users_products.py`。
- **约束**：数据库拒绝重复用户名、非法角色、负库存、非正价格等记录，减少脏数据。SQLite类型较宽松，当前约束不保证拒绝所有浮点输入；后续接口还需严格验证整数类型。
- **事务**：一组修改要么一起成功，要么一起撤销。本阶段已在隔离数据库验证“先改库存，再插入重复用户名失败”，库存修改确实被回滚。第3.3下单与第3.4取消已补充相应业务事务及失败回滚验证。

## 5. 做一次SQL查询

先运行 `init`，再在当前PowerShell中输入：

```powershell
.\.venv\Scripts\python.exe
```

进入Python的 `>>>` 提示符后，逐行输入以下代码（不要把 `>>>` 本身复制进去）：

```python
import sqlite3
from app.core.config import load_settings
db = sqlite3.connect(load_settings().database_path.as_uri() + '?mode=ro', uri=True)
db.execute('SELECT id, name, price_cents, stock FROM products WHERE active=1 AND stock>0 ORDER BY id').fetchall()
db.close()
exit()
```

这是只读连接。默认数据应返回ID 1、2、3、6。试着解释：为什么商品4与5没有出现？`WHERE`、`AND`、`ORDER BY`分别有什么作用？
再独立查出库存为0的商品，以及每种角色有多少用户。参考SQL如下：

```sql
SELECT id, name, stock FROM products WHERE stock = 0;
SELECT role, COUNT(*) AS user_count FROM users GROUP BY role;
```

## 6. 如何复跑验证

```powershell
.\.venv\Scripts\python.exe scripts/check_stage2a.py
```

本轮10项全部通过，报告在 `reports/stage-2a/verification.json`。
测试只在自动创建的临时数据库里修改和降级表结构，不清空 `data/orderlab.sqlite3`。
还已执行第1阶段8组回归和依赖检查。测试数量按两个阶段分别记录；不代表18条业务接口用例，也不是MySQL或并发验收。

完成数据库练习后，可继续 [登录与权限练习](06-auth-products.md) 和 [报价练习](07-quote.md)。订单存储练习见 [第3.2订单快照](08-order-storage.md)；下单练习见 [第3.3下单与幂等](09-create-orders.md)，取消说明见 [第3.4](10-cancel-orders.md)，支付说明见 [第4.1](11-payments.md)，退款见 [第4.2](12-refunds.md)，开发下一步为第4.3管理员对账。
