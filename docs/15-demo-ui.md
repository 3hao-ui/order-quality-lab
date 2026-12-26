# 15 演示页面与手工验收指南（第6阶段）

状态：已实现并验证通过（2026-12-10，见 `reports/stage-6/verification.json`）。页面由同服务 FastAPI 托管在 `GET /`，零额外前端构建链、零外网 CDN 依赖。

## 1. 启动与打开页面

```powershell
cd order-quality-lab
# 方式 A：使用默认 SQLite（data/orderlab.sqlite3）
.\.venv\Scripts\python.exe -m app

# 方式 B：使用本机 MySQL 8（需先启动 .\scripts\mysql-local.ps1 start）
$env:ORDERLAB_DATABASE_URL = 'mysql+pymysql://orderlab:OrderLab-Local-2027!@127.0.0.1:3306/orderlab_demo'
.\.venv\Scripts\python.exe -m app
```

启动后在浏览器访问 `http://127.0.0.1:8765/`（若修改了 `ORDERLAB_PORT` 则替换为对应端口）。

## 2. 页面设计要点

- **Token 仅存内存**：Bearer Token 只保存于页面 JS 内存变量中，不写 `localStorage`、`sessionStorage` 或 Cookie；刷新页面后会话自动清空，需要重新登录。
- **防 XSS 与防连点**：动态内容全部使用 DOM `textContent` 构建，禁用 `innerHTML`；提交按钮在请求期间禁用并展示“处理中...”，同时明确说明真正的防重与库存保护由服务端事务与幂等键承担。
- **金额与时间格式**：金额同时展示人民币元与精确整数分（如 `¥180.00 (18000 分)`）；后端返回的 UTC Unix 秒统一转换为北京时间（`Asia/Shanghai`, `UTC+8`）展示。
- **QA 请求追踪面板**：页面底部记录最近 HTTP 状态码、`X-Request-ID` 与脱敏 JSON 响应（隐藏 `password` 与 `access_token`），方便测试时直接对照服务端日志。

## 3. 手工演示与验收清单

1. **匿名浏览商品**：未登录即可看到 5 个在售商品（含库存为 0 的“缺货演示商品”），看不到已下架商品。
2. **普通用户登录与越权验证**：点击快捷填充 `student_a` 并登录；点击「越权测试：访问管理员对账」应收到服务端拦截的 `403`。
3. **计价与幂等下单**：勾选 1 件“便携硬盘”（20000 分），试算报价应显示满减 `2000`、运费 `0`、应付 `18000 分`；勾选“下单成功后保留当前 Key”，第一次提交返回 `201`，保持原商品再提交返回 `200`（不重复扣库存），修改商品数量再提交返回 `409`。
4. **支付、退款与取消闭环**：在“我的订单”对待支付订单点击「模拟支付」→ 状态变为 `paid` → 点击「全额退款」→ 状态变为 `refunded` 且库存恢复；再下一单点击「取消订单」→ 状态变为 `cancelled` 且库存恢复。
5. **归属隔离**：退出并登录 `student_b`，“我的订单”看不到 `student_a` 的历史订单。
6. **管理员审计与对账**：登录 `admin` 后，在“全部商品”可看到 6 个商品（含已下架），在“全平台订单”只读查看所有用户订单，在“账目对账”核对四状态计数、支付总额、退款总额与净额一致。
