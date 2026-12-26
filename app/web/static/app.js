"use strict";

(() => {
  // Token and user info live strictly in JS memory; refreshing the tab clears them.
  const state = {
    token: null,
    user: null,
    products: [],
    quantities: {},
    ordersPage: 1,
    ordersPageSize: 10,
    ordersTotal: 0,
    adminOrdersPage: 1,
    adminOrdersPageSize: 10,
    adminOrdersTotal: 0,
    traces: [],
  };

  const beijingFormatter = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });

  function $(id) {
    return document.getElementById(id);
  }

  function el(tag, options, children) {
    const node = document.createElement(tag);
    if (options) {
      if (options.className) node.className = options.className;
      if (options.text !== undefined) node.textContent = String(options.text);
      if (options.type) node.type = options.type;
      if (options.title) node.title = options.title;
      if (options.disabled !== undefined) node.disabled = Boolean(options.disabled);
      if (options.attrs) {
        for (const [k, v] of Object.entries(options.attrs)) {
          node.setAttribute(k, String(v));
        }
      }
    }
    if (children) {
      for (const child of children) {
        if (child !== null && child !== undefined) {
          node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
        }
      }
    }
    return node;
  }

  function clearNode(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function formatCents(cents) {
    const n = Number(cents || 0);
    return `¥${(n / 100).toFixed(2)} (${n} 分)`;
  }

  function formatBeijingTime(unixSeconds) {
    if (!unixSeconds) return "-";
    return `${beijingFormatter.format(new Date(Number(unixSeconds) * 1000))} (UTC+8)`;
  }

  function generateKey() {
    const ts = Date.now().toString(36);
    const rand = Math.random().toString(36).slice(2, 8);
    return `ui-${ts}-${rand}`;
  }

  function showBanner(kind, message) {
    const banner = $("global-banner");
    banner.hidden = false;
    banner.className = `banner banner-${kind}`;
    banner.textContent = message;
  }

  function hideBanner() {
    $("global-banner").hidden = true;
  }

  function sanitizeTraceData(value) {
    if (value === null || value === undefined) return value;
    if (Array.isArray(value)) return value.map(sanitizeTraceData);
    if (typeof value === "object") {
      const copy = {};
      for (const [k, v] of Object.entries(value)) {
        if (k === "password" || k === "access_token") {
          copy[k] = "***REDACTED***";
        } else {
          copy[k] = sanitizeTraceData(v);
        }
      }
      return copy;
    }
    return value;
  }

  function addTrace(entry) {
    state.traces.unshift(entry);
    if (state.traces.length > 10) {
      state.traces.length = 10;
    }
    renderTraces();
  }

  function renderTraces() {
    const container = $("inspector-list");
    clearNode(container);
    if (state.traces.length === 0) {
      container.appendChild(el("div", { className: "summary-empty", text: "尚无请求记录。" }));
      return;
    }
    for (const item of state.traces) {
      const details = el("details", { className: "inspector-item" });
      const statusClass = item.status >= 200 && item.status < 300 ? "pill-ok" : "pill-error";
      const summary = el("summary", { className: "inspector-summary" }, [
        el("span", { className: `pill ${statusClass}`, text: String(item.status || "ERR") }),
        el("span", { className: "mono", text: `${item.method} ${item.path}` }),
        el("span", { className: "mono", text: `request_id=${item.requestId || "-"}` }),
        el("span", { className: "hint-sm", text: `${item.durationMs} ms` }),
      ]);
      const pre = el("pre", {
        className: "inspector-pre",
        text: JSON.stringify(sanitizeTraceData(item.payload), null, 2),
      });
      details.appendChild(summary);
      details.appendChild(pre);
      container.appendChild(details);
    }
  }

  async function apiFetch(method, path, options = {}) {
    const { body = undefined, headers = {}, button = null, suppressAuthReset = false } = options;
    const reqHeaders = { ...headers };
    if (state.token) {
      reqHeaders.Authorization = `Bearer ${state.token}`;
    }
    let serializedBody = undefined;
    if (body !== undefined) {
      reqHeaders["Content-Type"] = "application/json";
      serializedBody = JSON.stringify(body);
    }

    let originalText = null;
    if (button) {
      button.disabled = true;
      originalText = button.textContent;
      button.textContent = "处理中...";
    }

    const started = performance.now();
    try {
      const response = await fetch(path, { method, headers: reqHeaders, body: serializedBody });
      const durationMs = Math.round(performance.now() - started);
      const requestId = response.headers.get("X-Request-ID") || "-";
      let payload = null;
      const text = await response.text();
      if (text) {
        try {
          payload = JSON.parse(text);
        } catch (_err) {
          payload = { raw: text };
        }
      }

      addTrace({ method, path, status: response.status, requestId, durationMs, payload });

      if (response.status === 401 && state.token && !suppressAuthReset) {
        state.token = null;
        state.user = null;
        syncAuthUI();
      }
      return { ok: response.ok, status: response.status, requestId, data: payload };
    } catch (err) {
      const durationMs = Math.round(performance.now() - started);
      addTrace({ method, path, status: 0, requestId: "-", durationMs, payload: { error: String(err) } });
      showBanner("error", `网络请求失败：${String(err)}`);
      return { ok: false, status: 0, requestId: "-", data: null };
    } finally {
      if (button) {
        button.disabled = false;
        button.textContent = originalText;
      }
    }
  }

  function statusPill(status) {
    const labels = {
      pending: "pending（待支付）",
      paid: "paid（已支付）",
      cancelled: "cancelled（已取消）",
      refunded: "refunded（已退款）",
    };
    return el("span", { className: `pill pill-${status}`, text: labels[status] || status });
  }

  function formatErrorMessage(res) {
    if (!res.data) return `请求失败 (${res.status}) [request_id=${res.requestId}]`;
    const base = `${res.status} ${res.data.code || ""}: ${res.data.message || "请求失败"}`;
    const reqPart = ` [request_id=${res.data.request_id || res.requestId}]`;
    if (Array.isArray(res.data.fields) && res.data.fields.length > 0) {
      const first = res.data.fields[0];
      return `${base} (${(first.loc || []).join(".")}: ${first.message})${reqPart}`;
    }
    return `${base}${reqPart}`;
  }

  function selectedItems() {
    const items = [];
    for (const [productIdStr, rawQty] of Object.entries(state.quantities)) {
      const qty = Number(rawQty);
      if (Number.isInteger(qty) && qty > 0) {
        items.push({ product_id: Number(productIdStr), quantity: qty });
      }
    }
    return items.sort((a, b) => a.product_id - b.product_id);
  }

  function renderProducts() {
    const tbody = $("products-tbody");
    clearNode(tbody);
    const allowEdge = $("allow-edge-qty").checked;
    const isCustomer = state.user && state.user.role === "customer";

    if (state.products.length === 0) {
      const tr = el("tr", null, [el("td", { attrs: { colspan: "6" }, text: "暂无在售商品。" })]);
      tbody.appendChild(tr);
      return;
    }

    for (const p of state.products) {
      const qtyVal = state.quantities[p.id] ?? 0;
      const input = el("input", {
        type: "number",
        className: "qty-input",
        attrs: {
          min: 0,
          max: 99,
          step: 1,
          value: qtyVal,
          "aria-label": `商品 ${p.name} 数量`,
        },
        disabled: !isCustomer || (!allowEdge && p.stock <= 0),
      });
      input.addEventListener("input", () => {
        const parsed = Number(input.value);
        if (!input.value || Number.isNaN(parsed) || parsed <= 0) {
          state.quantities[p.id] = 0;
        } else {
          state.quantities[p.id] = Math.trunc(parsed);
        }
      });

      const row = el("tr", null, [
        el("td", { className: "mono", text: String(p.id) }),
        el("td", { text: p.name }),
        el("td", { className: "mono", text: formatCents(p.price_cents) }),
        el("td", {
          className: "mono",
          text: p.stock === 0 ? "0（缺货）" : String(p.stock),
        }),
        el("td", null, [
          el("span", {
            className: p.active ? "pill pill-ok" : "pill pill-cancelled",
            text: p.active ? "在售" : "已下架",
          }),
        ]),
        el("td", null, [input]),
      ]);
      tbody.appendChild(row);
    }
  }

  function renderSummaryBox(title, data, noteText) {
    const box = $("quote-result-box");
    clearNode(box);
    box.appendChild(el("strong", { text: title }));
    if (noteText) {
      box.appendChild(el("p", { className: "hint-sm", text: noteText }));
    }
    const ul = el("ul", { className: "summary-lines" });
    for (const line of data.items || []) {
      ul.appendChild(
        el("li", {
          className: "mono",
          text: `#${line.product_id} ${line.name} × ${line.quantity} @ ${line.unit_price_cents} 分 = ${line.line_total_cents} 分`,
        })
      );
    }
    box.appendChild(ul);

    const totals = el("div", { className: "summary-totals mono" }, [
      el("span", { text: "原价合计" }),
      el("span", { text: formatCents(data.subtotal_cents) }),
      el("span", { text: "满减优惠" }),
      el("span", { text: `- ${formatCents(data.discount_cents)}` }),
      el("span", { text: "运费" }),
      el("span", { text: formatCents(data.shipping_cents) }),
      el("span", { className: "summary-grand", text: "应付总额" }),
      el("span", { className: "summary-grand", text: formatCents(data.total_cents) }),
    ]);
    box.appendChild(totals);
  }

  function renderItemSummaryText(items) {
    return (items || [])
      .map((item) => `${item.name} × ${item.quantity} (单价 ${item.unit_price_cents} 分)`)
      .join("；");
  }

  function renderAmountSummaryText(order) {
    return `原价 ${order.subtotal_cents} - 优惠 ${order.discount_cents} + 运费 ${order.shipping_cents} = 应付 ${order.total_cents}`;
  }

  function renderCustomerOrders(data) {
    const tbody = $("customer-orders-tbody");
    clearNode(tbody);
    state.ordersTotal = data.total || 0;
    const maxPage = Math.max(1, Math.ceil(state.ordersTotal / state.ordersPageSize));
    $("orders-page-info").textContent = `第 ${state.ordersPage} / ${maxPage} 页（共 ${state.ordersTotal} 单）`;
    $("orders-prev-btn").disabled = state.ordersPage <= 1;
    $("orders-next-btn").disabled = state.ordersPage >= maxPage;

    const orders = data.items || [];
    if (orders.length === 0) {
      tbody.appendChild(el("tr", null, [el("td", { attrs: { colspan: "6" }, text: "暂无订单。" })]));
      return;
    }

    for (const order of orders) {
      const actionBox = el("div", { className: "form-actions" });

      const detailBtn = el("button", { type: "button", className: "btn btn-secondary btn-sm", text: "详情" });
      detailBtn.addEventListener("click", () => loadOrderDetail(order.id, detailBtn));
      actionBox.appendChild(detailBtn);

      if (order.status === "pending") {
        const payBtn = el("button", { type: "button", className: "btn btn-primary btn-sm", text: "模拟支付" });
        payBtn.addEventListener("click", () => handleOrderAction(order.id, "pay", payBtn));
        const cancelBtn = el("button", { type: "button", className: "btn btn-danger btn-sm", text: "取消订单" });
        cancelBtn.addEventListener("click", () => handleOrderAction(order.id, "cancel", cancelBtn));
        actionBox.appendChild(payBtn);
        actionBox.appendChild(cancelBtn);
      } else if (order.status === "paid") {
        const refundBtn = el("button", { type: "button", className: "btn btn-warning btn-sm", text: "全额退款" });
        refundBtn.addEventListener("click", () => handleOrderAction(order.id, "refund", refundBtn));
        actionBox.appendChild(refundBtn);
      }

      tbody.appendChild(
        el("tr", null, [
          el("td", { className: "mono", text: `#${order.id}` }),
          el("td", null, [statusPill(order.status)]),
          el("td", { className: "mono", text: formatBeijingTime(order.created_at) }),
          el("td", { text: renderItemSummaryText(order.items) }),
          el("td", { className: "mono", text: renderAmountSummaryText(order) }),
          el("td", null, [actionBox]),
        ])
      );
    }
  }

  function renderOrderDetail(order) {
    const panel = $("order-detail-panel");
    panel.hidden = false;
    clearNode(panel);
    panel.appendChild(
      el("div", { className: "card-header" }, [
        el("strong", { text: `订单 #${order.id} 详情（快照与金额）` }),
        el("span", { className: "mono", text: `北京时间：${formatBeijingTime(order.created_at)}` }),
      ])
    );
    const list = el("ul", { className: "summary-lines" });
    for (const item of order.items || []) {
      list.appendChild(
        el("li", {
          className: "mono",
          text: `商品 #${item.product_id}「${item.name}」× ${item.quantity} | 快照单价 ${item.unit_price_cents} 分 | 行小计 ${item.line_total_cents} 分`,
        })
      );
    }
    panel.appendChild(list);
    panel.appendChild(
      el("div", {
        className: "mono",
        text: `状态：${order.status} | ${renderAmountSummaryText(order)} | 货币：${order.currency}`,
      })
    );
  }

  function renderAdminProducts(items) {
    const tbody = $("admin-products-tbody");
    clearNode(tbody);
    for (const p of items || []) {
      tbody.appendChild(
        el("tr", null, [
          el("td", { className: "mono", text: String(p.id) }),
          el("td", { text: p.name }),
          el("td", { className: "mono", text: formatCents(p.price_cents) }),
          el("td", { className: "mono", text: String(p.stock) }),
          el("td", null, [
            el("span", {
              className: p.active ? "pill pill-ok" : "pill pill-error",
              text: p.active ? "在售" : "已下架",
            }),
          ]),
        ])
      );
    }
  }

  function renderAdminOrders(data) {
    const tbody = $("admin-orders-tbody");
    clearNode(tbody);
    state.adminOrdersTotal = data.total || 0;
    const maxPage = Math.max(1, Math.ceil(state.adminOrdersTotal / state.adminOrdersPageSize));
    $("admin-orders-page-info").textContent = `第 ${state.adminOrdersPage} / ${maxPage} 页（共 ${state.adminOrdersTotal} 单）`;
    $("admin-orders-prev-btn").disabled = state.adminOrdersPage <= 1;
    $("admin-orders-next-btn").disabled = state.adminOrdersPage >= maxPage;

    const orders = data.items || [];
    if (orders.length === 0) {
      tbody.appendChild(el("tr", null, [el("td", { attrs: { colspan: "6" }, text: "全平台暂无订单。" })]));
      return;
    }

    for (const order of orders) {
      tbody.appendChild(
        el("tr", null, [
          el("td", { className: "mono", text: `#${order.id}` }),
          el("td", { className: "mono", text: `user_${order.user_id}` }),
          el("td", null, [statusPill(order.status)]),
          el("td", { className: "mono", text: formatBeijingTime(order.created_at) }),
          el("td", { text: renderItemSummaryText(order.items) }),
          el("td", { className: "mono", text: renderAmountSummaryText(order) }),
        ])
      );
    }
  }

  function renderReconciliation(rec) {
    const summary = $("reconcile-summary");
    clearNode(summary);
    const byStatus = rec.orders?.by_status || {};
    const flows = rec.flows || {};
    const cards = [
      ["对账结论", rec.consistent ? "一致 (consistent)" : `异常 (${(rec.anomalies || []).length} 条)`],
      ["订单总数", String(rec.orders?.total ?? 0)],
      ["pending / paid", `${byStatus.pending ?? 0} / ${byStatus.paid ?? 0}`],
      ["cancelled / refunded", `${byStatus.cancelled ?? 0} / ${byStatus.refunded ?? 0}`],
      ["支付流水", `${flows.payments?.count ?? 0} 笔 / ${formatCents(flows.payments?.total_cents ?? 0)}`],
      ["退款流水", `${flows.refunds?.count ?? 0} 笔 / ${formatCents(flows.refunds?.total_cents ?? 0)}`],
      ["净支付金额", formatCents(flows.net_paid_cents ?? 0)],
      ["对账时间", formatBeijingTime(rec.generated_at)],
    ];
    for (const [label, value] of cards) {
      summary.appendChild(
        el("div", { className: "kpi-card" }, [
          el("div", { className: "kpi-label", text: label }),
          el("div", { className: "kpi-value", text: value }),
        ])
      );
    }

    const wrap = $("reconcile-anomalies-wrap");
    const tbody = $("reconcile-anomalies-tbody");
    clearNode(tbody);
    const anomalies = rec.anomalies || [];
    wrap.hidden = anomalies.length === 0;
    for (const item of anomalies) {
      const exp = `${item.expected.payment_count}付(${item.expected.payment_cents}分) / ${item.expected.refund_count}退(${item.expected.refund_cents}分)`;
      const act = `${item.actual.payment_count}付(${item.actual.payment_cents}分) / ${item.actual.refund_count}退(${item.actual.refund_cents}分)`;
      tbody.appendChild(
        el("tr", null, [
          el("td", null, [el("span", { className: "pill pill-error", text: item.category })]),
          el("td", { className: "mono", text: item.order_id === null ? "null (孤儿)" : `#${item.order_id}` }),
          el("td", { className: "mono", text: item.flow_id === null ? "null" : `#${item.flow_id}` }),
          el("td", { className: "mono", text: exp }),
          el("td", { className: "mono", text: act }),
        ])
      );
    }
  }

  function syncAuthUI() {
    const loggedIn = Boolean(state.token && state.user);
    const role = state.user?.role || null;
    const badge = $("session-badge");
    $("logout-btn").hidden = !loggedIn;
    $("me-btn").hidden = !loggedIn;

    if (!loggedIn) {
      badge.className = "pill pill-neutral";
      badge.textContent = "未登录（匿名）";
      $("customer-workspace").hidden = false;
      $("customer-orders-card").hidden = true;
      $("admin-workspace").hidden = true;
    } else if (role === "customer") {
      badge.className = "pill pill-ok";
      badge.textContent = `已登录：${state.user.username} (customer)`;
      $("customer-workspace").hidden = false;
      $("customer-orders-card").hidden = false;
      $("admin-workspace").hidden = true;
    } else {
      badge.className = "pill pill-paid";
      badge.textContent = `已登录：${state.user.username} (admin)`;
      $("customer-workspace").hidden = true;
      $("customer-orders-card").hidden = true;
      $("admin-workspace").hidden = false;
    }
    renderProducts();
  }

  async function checkHealth() {
    const badge = $("health-badge");
    const res = await apiFetch("GET", "/health", { suppressAuthReset: true });
    if (res.ok && res.data?.status === "ok") {
      badge.className = "pill pill-ok";
      badge.textContent = `服务正常 v${res.data.version}`;
    } else {
      badge.className = "pill pill-error";
      badge.textContent = "服务异常";
    }
  }

  async function loadProducts(button = null) {
    const res = await apiFetch("GET", "/api/v1/products", { button });
    if (res.ok && res.data) {
      state.products = res.data.items || [];
      renderProducts();
    } else if (!res.ok) {
      showBanner("error", formatErrorMessage(res));
    }
  }

  async function loadCustomerOrders(button = null) {
    if (!state.token || state.user?.role !== "customer") return;
    const path = `/api/v1/orders?page=${state.ordersPage}&page_size=${state.ordersPageSize}`;
    const res = await apiFetch("GET", path, { button });
    if (res.ok && res.data) {
      renderCustomerOrders(res.data);
    } else if (!res.ok) {
      showBanner("error", formatErrorMessage(res));
    }
  }

  async function loadOrderDetail(orderId, button = null) {
    const res = await apiFetch("GET", `/api/v1/orders/${orderId}`, { button });
    if (res.ok && res.data) {
      renderOrderDetail(res.data);
    } else {
      showBanner("error", formatErrorMessage(res));
    }
  }

  async function handleOrderAction(orderId, action, button) {
    const res = await apiFetch("POST", `/api/v1/orders/${orderId}/${action}`, { button });
    if (res.ok && res.data) {
      const labelMap = { pay: "模拟支付成功", cancel: "订单已取消并释放库存", refund: "全额退款成功并返还库存" };
      showBanner("ok", `订单 #${orderId} ${labelMap[action]} [request_id=${res.requestId}]`);
      await Promise.all([loadProducts(), loadCustomerOrders()]);
      if (!$("order-detail-panel").hidden) {
        await loadOrderDetail(orderId);
      }
    } else {
      showBanner("error", formatErrorMessage(res));
    }
  }

  async function loadAdminData(button = null) {
    if (!state.token || state.user?.role !== "admin") return;
    const [prodRes, ordRes, recRes] = await Promise.all([
      apiFetch("GET", "/api/v1/admin/products"),
      apiFetch("GET", `/api/v1/admin/orders?page=${state.adminOrdersPage}&page_size=${state.adminOrdersPageSize}`),
      apiFetch("GET", "/api/v1/admin/reconciliation", { button }),
    ]);
    if (prodRes.ok && prodRes.data) renderAdminProducts(prodRes.data.items || []);
    if (ordRes.ok && ordRes.data) renderAdminOrders(ordRes.data);
    if (recRes.ok && recRes.data) renderReconciliation(recRes.data);
  }

  async function handleLogin(event) {
    event.preventDefault();
    const username = $("username-input").value;
    const password = $("password-input").value;
    const btn = $("login-btn");
    const res = await apiFetch("POST", "/api/v1/auth/login", {
      body: { username, password },
      button: btn,
      suppressAuthReset: true,
    });
    if (res.ok && res.data) {
      state.token = res.data.access_token;
      state.user = res.data.user;
      $("password-input").value = "";
      state.ordersPage = 1;
      state.adminOrdersPage = 1;
      $("order-detail-panel").hidden = true;
      syncAuthUI();
      showBanner("ok", `登录成功：${state.user.username}（角色 ${state.user.role}）[request_id=${res.requestId}]`);
      if (state.user.role === "customer") {
        await Promise.all([loadProducts(), loadCustomerOrders()]);
      } else {
        await loadAdminData();
      }
    } else {
      showBanner("error", formatErrorMessage(res));
    }
  }

  async function handleLogout() {
    const btn = $("logout-btn");
    const res = await apiFetch("POST", "/api/v1/auth/logout", { button: btn });
    state.token = null;
    state.user = null;
    $("order-detail-panel").hidden = true;
    syncAuthUI();
    if (res.ok) {
      showBanner("ok", `已退出登录，当前会话 Token 已在服务端撤销 [request_id=${res.requestId}]`);
    } else {
      showBanner("warn", formatErrorMessage(res));
    }
    await loadProducts();
  }

  async function handleQuote() {
    const items = selectedItems();
    if (items.length === 0) {
      showBanner("warn", "请先为至少一个商品填写购买数量（1～99）。");
      return;
    }
    const res = await apiFetch("POST", "/api/v1/orders/quote", {
      body: { items },
      button: $("quote-btn"),
    });
    if (res.ok && res.data) {
      renderSummaryBox("试算报价结果（只读，未占用库存）", res.data, `request_id=${res.requestId}`);
      showBanner("ok", `报价试算成功：应付 ${formatCents(res.data.total_cents)}`);
    } else {
      showBanner("error", formatErrorMessage(res));
    }
  }

  async function handleCreateOrder() {
    const items = selectedItems();
    if (items.length === 0) {
      showBanner("warn", "请先为至少一个商品填写购买数量（1～99）。");
      return;
    }
    const keyInput = $("idempotency-key-input");
    if (!keyInput.value.trim()) {
      keyInput.value = generateKey();
    }
    const key = keyInput.value.trim();
    const res = await apiFetch("POST", "/api/v1/orders", {
      headers: { "Idempotency-Key": key },
      body: { items },
      button: $("create-order-btn"),
    });
    if (res.ok && res.data) {
      const isReplay = res.status === 200;
      const title = isReplay
        ? `订单 #${res.data.id}（HTTP 200 幂等重放，未重复扣库存）`
        : `订单 #${res.data.id}（HTTP 201 创建成功，已扣库存）`;
      renderSummaryBox(title, res.data, `Idempotency-Key=${key} | request_id=${res.requestId}`);
      showBanner(isReplay ? "warn" : "ok", title);
      if (!$("keep-key-checkbox").checked) {
        keyInput.value = generateKey();
      }
      await Promise.all([loadProducts(), loadCustomerOrders()]);
    } else {
      showBanner("error", formatErrorMessage(res));
    }
  }

  function bindEvents() {
    $("login-form").addEventListener("submit", handleLogin);
    $("logout-btn").addEventListener("click", handleLogout);
    $("me-btn").addEventListener("click", async () => {
      const res = await apiFetch("GET", "/api/v1/auth/me", { button: $("me-btn") });
      if (res.ok && res.data) {
        showBanner("ok", `会话有效：${res.data.username} (${res.data.role}) [request_id=${res.requestId}]`);
      } else {
        showBanner("error", formatErrorMessage(res));
      }
    });

    for (const btn of document.querySelectorAll("[data-demo-user]")) {
      btn.addEventListener("click", () => {
        $("username-input").value = btn.getAttribute("data-demo-user") || "";
        $("password-input").value = btn.getAttribute("data-demo-pass") || "";
        hideBanner();
      });
    }

    $("allow-edge-qty").addEventListener("change", renderProducts);
    $("refresh-products-btn").addEventListener("click", () => loadProducts($("refresh-products-btn")));
    $("regen-key-btn").addEventListener("click", () => {
      $("idempotency-key-input").value = generateKey();
    });
    $("quote-btn").addEventListener("click", handleQuote);
    $("create-order-btn").addEventListener("click", handleCreateOrder);
    $("probe-admin-btn").addEventListener("click", async () => {
      const res = await apiFetch("GET", "/api/v1/admin/reconciliation", { button: $("probe-admin-btn") });
      if (res.ok) {
        showBanner("ok", `当前为管理员权限，允许访问对账接口 [request_id=${res.requestId}]`);
      } else {
        showBanner("warn", `服务端已拦截越权/未认证请求 -> ${formatErrorMessage(res)}`);
      }
    });

    $("refresh-orders-btn").addEventListener("click", () => loadCustomerOrders($("refresh-orders-btn")));
    $("orders-prev-btn").addEventListener("click", () => {
      if (state.ordersPage > 1) {
        state.ordersPage -= 1;
        loadCustomerOrders($("orders-prev-btn"));
      }
    });
    $("orders-next-btn").addEventListener("click", () => {
      state.ordersPage += 1;
      loadCustomerOrders($("orders-next-btn"));
    });

    $("refresh-reconcile-btn").addEventListener("click", async () => {
      const res = await apiFetch("GET", "/api/v1/admin/reconciliation", { button: $("refresh-reconcile-btn") });
      if (res.ok && res.data) {
        renderReconciliation(res.data);
        showBanner("ok", `对账刷新完成：consistent=${res.data.consistent} [request_id=${res.requestId}]`);
      } else {
        showBanner("error", formatErrorMessage(res));
      }
    });
    $("refresh-admin-products-btn").addEventListener("click", async () => {
      const res = await apiFetch("GET", "/api/v1/admin/products", { button: $("refresh-admin-products-btn") });
      if (res.ok && res.data) renderAdminProducts(res.data.items || []);
    });
    $("refresh-admin-orders-btn").addEventListener("click", async () => {
      const res = await apiFetch(
        "GET",
        `/api/v1/admin/orders?page=${state.adminOrdersPage}&page_size=${state.adminOrdersPageSize}`,
        { button: $("refresh-admin-orders-btn") }
      );
      if (res.ok && res.data) renderAdminOrders(res.data);
    });
    $("admin-orders-prev-btn").addEventListener("click", async () => {
      if (state.adminOrdersPage > 1) {
        state.adminOrdersPage -= 1;
        const res = await apiFetch(
          "GET",
          `/api/v1/admin/orders?page=${state.adminOrdersPage}&page_size=${state.adminOrdersPageSize}`,
          { button: $("admin-orders-prev-btn") }
        );
        if (res.ok && res.data) renderAdminOrders(res.data);
      }
    });
    $("admin-orders-next-btn").addEventListener("click", async () => {
      state.adminOrdersPage += 1;
      const res = await apiFetch(
        "GET",
        `/api/v1/admin/orders?page=${state.adminOrdersPage}&page_size=${state.adminOrdersPageSize}`,
        { button: $("admin-orders-next-btn") }
      );
      if (res.ok && res.data) renderAdminOrders(res.data);
    });

    $("clear-inspector-btn").addEventListener("click", () => {
      state.traces = [];
      renderTraces();
    });
  }

  document.addEventListener("DOMContentLoaded", async () => {
    $("idempotency-key-input").value = generateKey();
    bindEvents();
    syncAuthUI();
    renderTraces();
    await Promise.all([checkHealth(), loadProducts()]);
  });
})();
