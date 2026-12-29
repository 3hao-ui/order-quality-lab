# 极简数码商城质量实验室（Order Quality Lab）

`Python 3.12` | `FastAPI` | `SQLite 28/32 (4 skipped) · MySQL 8.4 CI 32/32` | `Stage 6 UI 3/3` | `Zero CDN`

> 基于 FastAPI + SQLAlchemy + Alembic 构建的订单交易、库存并发防超卖与只读财务对账质量验证平台：融合**极简数码商城**与 **QA 测试审计台**双视图，覆盖整数“分”计价边界、`Idempotency-Key` 幂等重放/冲突、RBAC 越权拦截、状态机流转、MySQL 8.4 六线程并发防超卖与 5 大一键闭环剧本。
>
> **在线演示（国内直连・免登录体验）**：https://modelscope.cn/studios/NATHAN03/order-quality-lab  
> **GitHub 源码与 CI**：https://github.com/3hao-ui/order-quality-lab

---

## 核心功能亮点

工业暖极简数码精品店 × 精密 QA 审计工作台双模式自由切换，**零外部 CDN 依赖、零构建链、零内联脚本、前端零明文密码、Token 仅驻留页面内存**（`app/web/*` 零外部资源与零 DOM XSS 危险 API）：

### V3.0 核心升级

- **零前端明文凭据**：彻底移除前端硬编码演示密码与 `data-demo-pass` / `data-quick-pass`，所有一键演示登录统一调用服务端 `POST /api/v1/auth/demo-login`（默认仅限本机、`15 分钟`短效、支持 `ORDERLAB_ENABLE_DEMO_LOGIN=0` 与 `production` 环境 Fail-Closed 403；云端公网演示需显式开启 `ORDERLAB_ENV=public-demo` + `ORDERLAB_DEMO_ALLOW_PROXY=1`）；手动登录表单 `POST /api/v1/auth/login` 保留用于 401 鉴权测试。
- **云网关穿透鉴权头兼容**：服务端支持 `X-OrderLab-Token` 透传头（避免反向代理网关剥离/覆写标准 `Authorization` 头导致匿名访客 `401/403`），前端本机直连保留双发 `Authorization: Bearer`，非本机环境仅发 `X-OrderLab-Token`，并在追踪抽屉与复制 `cURL` 中全量脱敏。
- **摄影棚实拍图库 + 动态 Hero 横幅 + 商品 Quick-View 详情弹窗**：双栏 Hero 展示本地 `hero_desk_cinema.webp` 实景动效；商品卡片、购物袋抽屉、凑单推荐与订单缩略图升级为本地 `720×480` 实拍图（加载异常时自动平滑回退内联 `<svg>` 矢量插画）；点击商品图或标题打开 Apple Store 风格详情弹窗，支持 3 条硬件工艺参数、满减权益提示、实时同步加购步进器，以及 `#1` 键盘静态高清图 / `prod_1_turntable.webp` 动态光影检视切换。
- **PB-05 会话无损审计闭环**：`PB-05` 使用临时管理员 Token 执行对账并即时调用 `/api/v1/auth/logout` 吊销，在视图 2 显示绿色/红色核验回执（`consistent=true` · 净支付），全程保留 `student_a` 买家会话不覆盖；同步完善管理员订单买家标识映射、移动端紧凑会话徽章与凑单推荐差额过滤。

### 视图 1（默认）：极简数码商城（Storefront）

- **本地摄影棚实拍与动效资产（离线可用）**：内置 `hero_desk_cinema.webp`、`prod_1_turntable.webp` 及 6 件演示商品的 `720×480` 摄影棚实拍图（配合 7 组内联 `<svg>` 矢量兜底），支持零外网离线渲染。
- **商品 Quick-View 详情弹窗**：点击商品卡片图片或标题查看高清 3:2 展台图、核心工艺参数、促销提示与实时同步数量步进器（支持 `Escape` / 遮罩点击关闭）。
- **分类筛选 / 搜索 / 仅看有货**：按外设、存储、配件等分类快速筛选，结合关键词搜索与现货开关。
- **滑出式购物袋抽屉（Slide-Over Bag Drawer）**：内置“满 ¥99 免 ¥10 运费 · 满 ¥200 减 ¥20”双里程碑进度条、智能凑单推荐（Cross-sell）、游客快捷登录（`student_a`）、服务端实时报价核验与下单结算闭环。
- **可视化买家订单历史卡片**：展示订单商品缩略图、订单状态进度时间轴、金额汇总与“再来一单”快捷回加购物袋。
- **顶部账号快速切换弹窗**：支持演示账号（`student_a` / `student_b` / `admin`）一键切换并查看当前会话角色。

### 视图 2：QA 测试与审计台（QA Workbench）

- **`data-testid` DOM X-Ray 透视开关**：一键叠加虚线轮廓与 `data-testid` 标识标签，方便编写 UI 自动化定位与现场演示。
- **5 大核心剧本一键演练（`PB-01`～`PB-05`）与批跑器**：支持单剧本触发及“一键连跑 5 大核心剧本”，实时汇总 `5 / 5 PASS` 结果：
  1. `PB-01`：幂等下单重放（`201 → 200`，不重扣库存）
  2. `PB-02`：同 Key 改清单冲突（预期 `409`）
  3. `PB-03`：超库存下单拦截（预期 `409`）
  4. `PB-04`：普通用户越权访问管理员对账（预期 `403`）
  5. `PB-05`：下单 → 支付 → 全额退款 → 临时管理员 Token 对账验证 `consistent=true` 并自动吊销临时 Token（保留 `student_a` 买家会话）
- **交互式 4 节点订单生命周期状态机**：实时高亮联动 `pending 待支付` → `paid 已支付` → `refunded 已退款`（以及分支 `cancelled 已取消`）。
- **故障注入与权限探测**：内置 `allow-edge-qty` 越界数量开关（验证 `409` 拦截）、`Idempotency-Key` 保留/重放/冲突控制（`200` / `409`）与越权对账探测（`403`）。
- **Stripe 风格管理员财务对账仪表盘**：清晰展示 `账目 100% 守恒 (consistent)` 护盾横幅、KPI 指标卡片、异常明细表、全量商品（含已下架）与全平台只读订单视图。
- **内置 R01～R10 QA 覆盖度档案（Coverage Dossier）**：映射 10 大验收域、48 条测试用例（`TC-001`～`TC-048`）、32 项 `pytest` 自动化测试与 6 线程 MySQL 8.4 InnoDB 并发竞争验证；支持按 `P0`、幂等、财务、安全标签筛选并一键联动对应剧本演练。

### 全局悬浮工具：可折叠请求追踪面板（Request Inspector）

- **右下角悬浮胶囊与深色抽屉**：实时记录最近 25 条请求的方法、状态码、耗时（`ms`）、脱敏请求/响应 JSON（隐藏 `password` 与 `access_token`，`Authorization` 与 `X-OrderLab-Token` 均掩码脱敏）。
- **一键复制排障凭证**：支持一键复制 `X-Request-ID` 与脱敏 `cURL` 命令，直接对照服务端结构化日志或终端复现。

---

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

启动后在浏览器打开本机 `127.0.0.1:8765` 的对应路径：
- 演示页面（V3.0 双视图商城 & QA 工作台）：`/`
- 接口文档（OpenAPI）：`/docs`
- 健康检查：`/health`

演示账号（公开演示角色，见 [docs/05-database.md](docs/05-database.md)）：
- 普通买家：`student_a` / `student_b`（用于商城下单、归属隔离、越权验证）
- 管理员：`admin`（用于全量商品、全平台订单与只读对账）

## 2. Docker 容器化部署（适配魔搭创空间 `7860` 端口）

```bash
docker build -t order-quality-lab .
docker run --rm -p 7860:7860 order-quality-lab
```

镜像基于 `python:3.12-slim` 并使用阿里云国内 PyPI 源加速构建，默认将演示 SQLite 种子库建于 `/tmp/orderlab.sqlite3`（容器重启自动还原干净演示库），默认以 `ORDERLAB_ENV=public-demo` + `ORDERLAB_DEMO_ALLOW_PROXY=1` 监听 `0.0.0.0:${PORT:-7860}`。

## 3. 运行测试与 GitHub Actions CI

仓库已配置双任务 [GitHub Actions CI](.github/workflows/ci.yml)（`sqlite-and-ui-gates` 与 `mysql84-concurrency`）：

```powershell
# 1) pytest 自动化套件（SQLite：28 passed, 4 skipped）
.\.venv\Scripts\python.exe -m pytest -v

# 2) pytest 自动化套件（真实 MySQL 8.4 全量：32 passed, 0 skipped）
$env:ORDERLAB_PYTEST_BACKEND = 'mysql'
.\.venv\Scripts\python.exe -m pytest -v

# 3) 阶段专项门禁脚本
.\.venv\Scripts\python.exe scripts/check_stage1.py     # HTTP 烟雾与日志关联（8 项）
.\.venv\Scripts\python.exe scripts/check_stage2a.py    # 数据库迁移与约束（10 项）
.\.venv\Scripts\python.exe scripts/check_stage2b.py    # 认证、会话与角色隔离（12 项）
.\.venv\Scripts\python.exe scripts/check_stage6_ui.py  # 演示页面安全、离线与端到端 API（3 项）
```

## 4. 核心工程文档

- [需求与验收规则（R01～R10）](docs/01-需求与验收.md)
- [系统架构](docs/02-系统架构.md) 与 [分阶段实施计划](docs/03-实施计划.md)
- [MySQL 8 双库运行与并发差异](docs/14-mysql.md) 与 [演示页面验收指南](docs/15-demo-ui.md)
- [R01～R10 需求覆盖追溯矩阵与 48 条测试用例](docs/16-test-cases.md)
- [Postman 接口集合与使用说明](postman/README.md)
- [独立 SQL 核对脚本（快照与 MySQL 对账）](sql/02-mysql-reconciliation.sql)
- [测试执行报告](reports/stage-7/README.md)
