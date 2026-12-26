# 第6阶段演示页面实际验证

执行日期：2026-12-10（北京时间）。Windows 11 x64、Python 3.12.3、SQLite（同服务托管纯 HTML/CSS/Vanilla JS，零新增依赖、零外网 CDN）。

命令：`.\.venv\Scripts\python.exe scripts/check_stage6_ui.py`。

| 组 | 核对内容 |
|---|---|
| 1 | `GET /`（200, `text/html; charset=utf-8`, `Cache-Control: no-store`, 32 位 `X-Request-ID`）、`/static/styles.css`、`/static/app.js` 正常返回；`/openapi.json` 不包含页面路由；`/not-found` 保持 404 JSON 错误 |
| 2 | 静态安全与离线审计：零外网 HTTP/HTTPS 资源、无内联 `<script>`、无 `localStorage`/`sessionStorage`/`document.cookie`、无 `innerHTML` 等 DOM XSS 汇点；包含北京时间（`Asia/Shanghai`）转换与 `Idempotency-Key` / `Bearer` 请求头；JS 引用 ID 与 HTML 100% 匹配 |
| 3 | 页面对接完整端到端接口闭环：匿名在售目录（5 件）→ 普通用户登录/报价/下单（201）/同键重放（200）/同键异体冲突（409）/越权访问对账被拦截（403）/支付/全额退款/下单取消/订单列表与详情 → 管理员登录/全部商品（6 件含下架）/全量订单/对账一致 → 退出撤销会话 |

证据见 `reports/stage-6/verification.json`；手工演示与验收清单见 `docs/15-demo-ui.md`。
