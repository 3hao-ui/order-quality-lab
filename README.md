# 订单与退款质量验证平台（Order Quality Lab）

项目定位：面向软件测试实习求职的个人软件测试实践项目。

**当前状态：技术 V1（第 0～8 阶段）全部完成并验收通过**（包含 SQLite、真实 MySQL 8.4.9、同服务演示页面、R01～R10 测试用例集、Postman 集合、`pytest + requests + SQL` 自动化套件与求职演示/面试材料；用户个人集中学习与动手补充练习待本人完成）。最新记录以 [STATUS.md](STATUS.md) 为准。

换电脑时先阅读上级目录的 [交接说明.md](../交接说明.md)，以解压后的实际目录为准。

## 1. 快速启动（SQLite 或真实 MySQL 8）

```powershell
cd order-quality-lab

# 方式 A：默认 SQLite 模式（data/orderlab.sqlite3）
.\.venv\Scripts\python.exe -m app

# 方式 B：本机 MySQL 8 模式（需先启动 MySQL）
.\scripts\mysql-local.ps1 start
$env:ORDERLAB_DATABASE_URL = 'mysql+pymysql://orderlab:OrderLab-Local-2027!@127.0.0.1:3306/orderlab_demo'
.\.venv\Scripts\python.exe -m app
```

启动后访问：
- 演示页面（QA 工作台）：`http://127.0.0.1:8765/`
- 接口文档（OpenAPI）：`http://127.0.0.1:8765/docs`
- 健康检查：`http://127.0.0.1:8765/health`

## 2. 运行测试与验证命令

```powershell
# 1) pytest 自动化套件（SQLite：24 passed, 4 skipped）
.\.venv\Scripts\python.exe -m pytest -v --junitxml=reports/stage-7/junit-sqlite.xml

# 2) pytest 自动化套件（真实 MySQL 8.4.9 全量：28 passed, 0 skipped）
$env:ORDERLAB_PYTEST_BACKEND = 'mysql'
.\.venv\Scripts\python.exe -m pytest -v --junitxml=reports/stage-7/junit-mysql.xml

# 3) 阶段专项验收脚本
.\.venv\Scripts\python.exe scripts/check_stage5_mysql.py   # 真实 MySQL 8（9 组）
.\.venv\Scripts\python.exe scripts/check_stage6_ui.py      # 演示页面（3 组）
```

## 3. 核心文档与作品集入口

- [需求与验收规则 (R01～R10)](docs/01-需求与验收.md)
- [系统架构](docs/02-系统架构.md) 与 [分阶段实施计划](docs/03-实施计划.md)
- [MySQL 8 双库运行与并发差异](docs/14-mysql.md) 与 [演示页面验收指南](docs/15-demo-ui.md)
- [R01～R10 需求覆盖追溯矩阵与 48 条测试用例](docs/16-test-cases.md)
- [Postman 接口集合与使用说明](postman/README.md)
- [独立 SQL 核对脚本（快照与 MySQL 对账）](sql/02-mysql-reconciliation.sql)
- [第 7 阶段测试执行报告](reports/stage-7/README.md)
- [第 8 阶段：5 分钟演示脚本、简历草稿、15 道面试问答与学习清单](docs/17-demo-and-interview.md)

## 4. 简历与面试口径提醒

- 如实表述为**个人软件测试实践项目**，不冒充企业实习经历或线上故障。
- 清楚区分 AI 辅助搭建的被测业务系统与本人实际运行验证、手工/自动化测试设计与分析结论。
- 教学练习包 [qa-intern-starter](../qa-intern-starter/README.md) 的旧接口规则与测试数字不混入本项目。
