# 14 MySQL 8 双库运行与并发差异（第5阶段）

状态：已实现并验证通过（2026-12-10，MySQL Community Server 8.4.9，见 `reports/stage-5/verification.json`）。本文供后续集中学习与面试复盘使用。

## 1. 本机 MySQL 8 启动与切换

本机独立的 MySQL 8.4.9 放置在项目工作区外部的 `%LOCALAPPDATA%\orderlab-mysql\`（不打入交接压缩包），监听 `127.0.0.1:3306`，内置两个库与最小权限账号 `orderlab`：

- `orderlab_demo`：本地手动演示与浏览器操作使用。
- `orderlab_test`：仅供自动化脚本重置与故障注入（脚本强制校验库名必须以 `_test` 结尾）。

常用命令（在 `order-quality-lab` 目录执行）：

```powershell
# 查看/启停本机 MySQL 8
.\scripts\mysql-local.ps1 status
.\scripts\mysql-local.ps1 start
.\scripts\mysql-local.ps1 stop

# 切换到 MySQL 演示库初始化并启动服务
$env:ORDERLAB_DATABASE_URL = 'mysql+pymysql://orderlab:OrderLab-Local-2027!@127.0.0.1:3306/orderlab_demo'
.\.venv\Scripts\python.exe -m app.db init
.\.venv\Scripts\python.exe -m app.db inspect
.\.venv\Scripts\python.exe -m app
```

若取消 `$env:ORDERLAB_DATABASE_URL`（`Remove-Item Env:ORDERLAB_DATABASE_URL`），应用自动回退到默认的 SQLite 文件 `data/orderlab.sqlite3`。`app/core/config.py` 的 `safe_database_label()` 会在 CLI 输出中隐藏密码（显示为 `orderlab:***@127.0.0.1:3306/...`）。

## 2. 为什么必须过真实 MySQL（SQLite 通过不等于 MySQL 通过）

| 维度 | SQLite 表现 | MySQL 8 真实表现与本项目处理 |
|---|---|---|
| **默认大小写规则** | 二进制逐字节比较，天然区分大小写 | 默认 `utf8mb4_0900_ai_ci` 不区分大小写且忽略重音；`0007_mysql_collation` 将 `username`、`token_hash`、`request_key`、`request_hash` 显式设为 `utf8mb4_bin` |
| **中文长度函数** | `length()` 对文本按字符数统计 | `length()` 按 UTF-8 字节数（1 个汉字 3 字节）；MySQL DDL 改为 `char_length(...)` |
| **字段长度与约束报错** | 不强制截断 `VARCHAR(120)`，超长靠 `CHECK` 报 `IntegrityError` | 严格模式 `STRICT_TRANS_TABLES` 下超长抛 `DataError(1406)`；`CHECK` 违约抛 `OperationalError(3819)` |
| **SQLite 类型亲和补丁** | 需 `typeof(...) = 'integer'` 防止存入小数/文本 | MySQL 强类型列无需该补丁，模型与 `0005`/`0006` 使用 `.ddl_if(dialect="sqlite")` 隔离 |
| **聚合返回值类型** | `SUM()` 返回 Python `int` | `PyMySQL` 对整数列 `SUM()` 返回 `decimal.Decimal`；`reconciliation.py` 显式转为 `int` |
| **并发与锁模型** | 库级写锁，碰撞抛 `SQLITE_BUSY` | InnoDB 行级锁 + `REPEATABLE-READ`；条件 `UPDATE ... WHERE status='pending'` 执行当前读并由数据库行锁串行化竞争，`1205/1213` 锁异常映射到 503 重试 |
| **历史降级与外键索引** | 允许先 `drop_index` 再 `drop_table` | `0002`～`0004` 降级顺序会触发 InnoDB `ERROR 1553`（索引被外键占用）；保留历史迁移不改，测试重置直接清空 `_test` 库再从空库升级 |

## 3. 独立 SQL 对账验证要点

`sql/02-mysql-reconciliation.sql` 演示了如何不依赖后端业务代码，直接用独立 SQL 核对账目：

1. **先分表 `GROUP BY`，再 `LEFT JOIN` 主表**：若直接把 `orders` 同时连接 `payments` 和 `refunds`，一旦出现重复流水就会产生笛卡尔乘积，导致 `SUM(amount_cents)` 被翻倍放大。
2. **同时核对笔数与金额**：必须核对 `payment_count` 与 `payment_cents`、`refund_count` 与 `refund_cents`，否则“多收 1 笔 + 多退 1 笔”净额可能恰好抵消而漏检。
3. **异常测试只在 `_test` 库做**：触发器故障注入（`BEFORE INSERT ... SIGNAL SQLSTATE '45000'`）和缺流水/金额不符夹具仅在 `orderlab_test` 运行并立即清理，绝不污染 `orderlab_demo`。
