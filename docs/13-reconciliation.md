# 13 管理员对账（第4.3阶段）

状态：已实现并验证通过（2026-11-25，14组，见 reports/stage-4c/verification.json）。规则来源为 `01-需求与验收.md` 的对账不变量矩阵；本文固定 V1 响应契约、异常类别与验证范围。对账只读，不自动修复。

## 1. 接口契约

`GET /api/v1/admin/reconciliation`

- 仅 admin。无凭据 401，customer 403；错误结构同全局统一错误。
- V1 不接受任何查询参数与非空请求体；出现即 422，不回显输入。
- 响应头 `Cache-Control: no-store`，并带 `X-Request-ID`。
- 只读：单次读事务内完成，不写任何表、不修数据、不产生审计。
- 未实现筛选项不暴露：V1 无分页、无时间窗、无状态过滤参数。

响应体（整数金额单位为分，时间 UTC Unix 秒）：

```json
{
  "generated_at": 1764000000,
  "currency": "CNY",
  "orders": {
    "total": 4,
    "by_status": {"pending": 1, "paid": 1, "cancelled": 1, "refunded": 1}
  },
  "flows": {
    "payments": {"count": 2, "total_cents": 38600},
    "refunds": {"count": 1, "total_cents": 19300},
    "net_paid_cents": 19300
  },
  "consistent": false,
  "anomalies": [
    {
      "category": "missing_payment",
      "order_id": 7,
      "flow_id": null,
      "expected": {"payment_count": 1, "refund_count": 0,
                    "payment_cents": 19300, "refund_cents": 0},
      "actual": {"payment_count": 0, "refund_count": 0,
                 "payment_cents": 0, "refund_cents": 0}
    }
  ]
}
```

字段口径：

- `orders.by_status` 固定四个键 pending/paid/cancelled/refunded，缺失状态补 0。
- `flows` 统计 payments/refunds 表全部流水行（含孤儿流水），净额 = 支付合计 - 退款合计；退款金额为正数，方向由表区分。
- `consistent` 为真当且仅当 `anomalies` 为空。
- `anomalies` 按 (category, order_id, flow_id) 升序稳定排序；`order_id` 仅孤儿流水为 null；`flow_id` 指向引发该异常的单笔流水（缺流水类为 null，重复类为多余流水中最小 id，金额不符类为该笔流水 id）。
- `expected`/`actual` 的金额字段：期望金额取订单 total_cents（该状态不应有流水时为 0）；actual 为该订单流水行数与金额合计（无流水为 0）。

## 2. 不变量与异常类别

每订单不变量（同 01 需求矩阵）：

| 订单状态 | 支付 | 退款 |
|---|---|---|
| pending | 0 笔 | 0 笔 |
| cancelled | 0 笔 | 0 笔 |
| paid | 恰好 1 笔且金额 = total_cents | 0 笔 |
| refunded | 恰好 1 笔且金额 = total_cents | 恰好 1 笔且金额 = total_cents |

固定异常类别（V1 全集合，不新增别名）：

| category | 触发条件 |
|---|---|
| missing_payment | paid/refunded 且支付 0 笔 |
| duplicate_payment | 支付 > 1 笔 |
| payment_amount_mismatch | 支付恰 1 笔且金额 ≠ total_cents |
| unexpected_payment | pending/cancelled 且支付 > 0 笔 |
| missing_refund | refunded 且退款 0 笔 |
| duplicate_refund | 退款 > 1 笔 |
| refund_amount_mismatch | 退款恰 1 笔且金额 ≠ total_cents |
| unexpected_refund | pending/cancelled/paid 且退款 > 0 笔 |
| orphan_payment | 支付行的 order_id 不存在 |
| orphan_refund | 退款行的 order_id 不存在 |

判定顺序：先笔数（missing/duplicate），笔数为 1 才判金额不符；状态不应有流水时只报 unexpected_*，不重复报金额不符。一个订单可同时命中多个类别（如 duplicate_payment 与 unexpected_refund）。笔数和金额都检查，不能只看净额。

## 3. 聚合策略

- 支付、退款分别 `GROUP BY order_id` 聚合出 (count, sum)，再在内存中与订单左关联；保留无流水订单。
- 禁止把 payments 与 refunds 直接 JOIN 订单后 SUM（会重复累计）。
- 孤儿流水 = 聚合结果中 order_id 不在订单 id 集合内的行。
- 全程 SELECT；会话结束不提交任何写入。

## 4. 验证范围（check_stage4c.py）

1. 权限与契约：匿名 401、customer 403、admin 200；no-store 与 X-Request-ID；查询参数/非空 body 均 422；OpenAPI 含该路径且 tag=admin；字段类型与固定键集合一致。
2. 空库：仅种子数据时 total=0、四状态 0、flows 全 0、consistent=true、anomalies=[]。
3. 正常链路：真实 HTTP 造出 pending/paid/cancelled/refunded 四状态订单（含满减与运费手算金额），对账结果与手算及独立 SQL 聚合一致。
4. 只读证明：调用前后全库逐行快照（含审计、流水、库存）完全相同。
5. 异常夹具（隔离临时库直接 SQL 造数，服务只识别不修复）：上表 10 类各至少 1 例，类别、order_id、expected/actual 均断言。
6. 重复流水与孤儿流水夹具使用专用重建库：复制 DDL 但去掉 payments/refunds 的唯一约束造重复行；孤儿行在夹具连接内关闭外键插入。正式库约束不改、不暴露造错 API。
7. 日志：对账请求有 request_id 与 path；日志与响应不含 Token/密码/请求键。
8. 重启后对账仍可用；独立 SQL 期望不由被测聚合代码产生。

正式演示库不插入对账测试订单；所有造数仅在临时库。MySQL 侧对账验证留待第 5 阶段，SQLite 通过不代表 MySQL 通过。
