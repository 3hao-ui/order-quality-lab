# 第5阶段真实 MySQL 8 验证报告

执行日期：2026-12-10（北京时间）。Windows 11 x64、Python 3.12.3、MySQL Community Server 8.4.9（本机独立实例 `127.0.0.1:3306`）。

新增依赖：`PyMySQL==1.2.4`、`cryptography==51.0.1`（已同步锁定至 `requirements.txt` 并刷新 `../runtime/wheels-win64-py312`）。

命令：`.\.venv\Scripts\python.exe scripts/check_stage5_mysql.py`（针对独立可销毁测试库 `orderlab_test`）。

## 1. 核对结论

- **第5阶段 MySQL 专项检查 9/9 组全部通过**（耗时 13.479 秒），证据见 `reports/stage-5/verification.json`。
- **原有 10 套 SQLite 阶段回归全部通过**（`check_stage1.py` ～ `check_stage4c.py` 依次 8/10/12/12/10/16/14/16/18/14 组通过）。
- **双库隔离**：正式 MySQL 演示库 `orderlab_demo` 与 SQLite 演示库 `data/orderlab.sqlite3` 均已升级至 `0007_mysql_collation`（3 用户、6 商品、0 订单/流水），测试全程未修改两份演示库。

| 组 | 核对内容 |
|---|---|
| 1 | MySQL 8.4.9 环境核对（全表 InnoDB、严格 `sql_mode`、UTC `+00:00` 会话时区、`REPEATABLE-READ`）与 `*_test` 清理保护（拒绝非 `_test` 库与 SQLite） |
| 2 | 空库从头迁移至 `0007_mysql_collation`、无 SQLite 专属 `typeof` 约束、`0007 ↔ 0006` 升降级、`alembic check` 零漂移 |
| 3 | `utf8mb4_bin` 排序规则核对；HTTP 验证 `Student_A` 登录 401、`CaseKey-1` 与 `casekey-1` 独立下单；中文 50 字可写库、空串触发 `CHECK`（3819）、121 字触发严格长度拒绝（1406） |
| 4 | `python -m app.db init/seed/inspect` 幂等补缺与编辑保留；输出脱敏密码且无明文密码/哈希泄漏；非法 `ORDERLAB_DATABASE_URL` 校验 |
| 5 | 真实 MySQL 完整 HTTP 链路：登录/退出、角色与归属、计价边界、创建/重放/键冲突、改名改价改下架后快照与取消保留历史、支付/取消互斥、全额退款及 5 条 `audit_events` 关联 |
| 6 | 多商品部分缺货回滚；MySQL `BEFORE INSERT` 触发器故障注入（`audit_events`/`payments`/`refunds`）返回 500 且库内零部分残留 |
| 7 | 6 线程 `threading.Barrier` 同步并发竞争：同键下单（1×201 + 5×200）、最后库存 1 抢单（1×201 + 5×409）、双支付（6×200 仅 1 流水）、支付与取消竞争（严格单胜者）、双退款（6×200 仅 1 退款）、退款与重复支付竞争（终态 `refunded`，1 支付 1 退款） |
| 8 | 独立 `JOIN + GROUP BY` SQL 核对 `GET /api/v1/admin/reconciliation`（含 `Decimal` 转纯 `int` 验证）及 3 类隔离异常夹具只读识别 |
| 9 | 测试前后比对确认 `orderlab_demo` 与 `data/orderlab.sqlite3` 完全未被改动 |

## 2. 本阶段真实发现的 SQLite 与 MySQL 差异

1. **历史迁移降级顺序差异**：`0002`～`0004` 的 `downgrade()` 在 `drop_table` 之前显式调用 `drop_index`；SQLite 允许，但 MySQL InnoDB 因外键依赖该索引而报 `ERROR 1553`。按“不改动历史迁移 0001～0006”原则保持原迁移文件不变，测试库重建改用清理保护下的表删除后从空库执行 `upgrade("head")`。
2. **字符串超长与 CHECK 错误类型差异**：MySQL 严格模式下 `VARCHAR(120)` 超长直接抛出 `DataError(1406)`，空串触发 `CHECK` 约束抛出 `OperationalError(3819)`；不同于 SQLite 统一抛出 `IntegrityError`。
3. **`SUM()` 返回类型差异**：MySQL 对整数列 `SUM()` 返回 `decimal.Decimal`，`app/services/reconciliation.py` 已显式转为 Python `int`。
4. **排序规则与中文字符长度**：MySQL 默认 `utf8mb4_0900_ai_ci` 大小写不敏感且 `length()` 按 UTF-8 字节计算。通过 `0007_mysql_collation` 将 `users.username`、`sessions.token_hash`、`orders.request_key`、`orders.request_hash` 设为 `utf8mb4_bin`，并将商品/快照名称约束切换为 `char_length(...)`。
5. **本地触发器权限**：MySQL 8.4 默认开启 `log_bin`，在最小权限账号 `orderlab` 下执行测试触发器故障注入需本机配置 `log_bin_trust_function_creators=1`（仅用于本机测试库，生产不需要）。
