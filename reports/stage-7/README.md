# 第7阶段测试作品集实际执行报告

执行日期：2026-12-10（北京时间）。Windows 11 x64、Python 3.12.3、`pytest==9.2.0`、`requests==2.34.2`。

## 1. 交付物清单

- **需求追溯与测试用例集**：`docs/16-test-cases.md`（覆盖 `R01～R10` 的 48 条结构化用例 `TC-001`～`TC-048`，明确区分真实工程问题与隔离测试夹具）。
- **Postman 测试资产**：`postman/order-quality-lab.postman_collection.json`、`postman/local.postman_environment.json`、`postman/README.md`（7 个文件夹、已通过 Python JSON 解析校验，内置 `pm.test(...)` 状态/金额/追踪头断言）。
- **独立 `pytest + requests + SQL` 自动化套件**：`tests/`（28 项测试，每次运行前由 `reset_test_database` 清空隔离测试库并重置种子数据，彼此完全独立、可任意顺序执行）：
  - `tests/unit/test_pricing_and_config.py`（10 项：8 组手算计价边界参数化 + 配置脱敏 + 锁错误识别）
  - `tests/api/test_auth_and_permissions.py`（3 项：Token SHA256 哈希/单会话退出、401/403 权限隔离、跨用户 404）
  - `tests/api/test_orders_and_state_machine.py`（8 项：6 组 422 非法输入参数化、幂等重放/409冲突/大小写敏感/快照不变、取消/支付/全额退款状态机）
  - `tests/db/test_transactions_and_reconciliation.py`（3 项：多商品部分缺货全回滚、独立 SQL 聚合对账与异常识别、演示页面冒烟）
  - `tests/concurrency/test_mysql_concurrency.py`（4 项 `@pytest.mark.mysql`：6 线程同步起跑同键下单、最后库存抢单、双支付、支付/取消竞争、双退款、退款/支付竞争）

## 2. 真实执行结果

| 运行后端 | 命令 | 结果 | JUnit XML 证据 |
|---|---|---|---|
| **SQLite（临时隔离库）** | `.\.venv\Scripts\python.exe -m pytest -v --junitxml=reports/stage-7/junit-sqlite.xml` | **24 passed, 4 skipped**（11.16s；仅跳过 `@pytest.mark.mysql`） | `reports/stage-7/junit-sqlite.xml` |
| **MySQL 8.4.9（`orderlab_test`）** | `$env:ORDERLAB_PYTEST_BACKEND='mysql'; .\.venv\Scripts\python.exe -m pytest -v --junitxml=reports/stage-7/junit-mysql.xml` | **28 passed, 0 failed, 0 skipped**（16.92s） | `reports/stage-7/junit-mysql.xml` |

注：Postman 集合已完成结构校验并附完整 `pm.test` 脚本，待你在本机 Postman 桌面端导入并一键跑完 Runner 作为个人动手截图证据。
