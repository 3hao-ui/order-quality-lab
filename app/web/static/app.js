"use strict";

(() => {
  // Token and user info live strictly in JS memory; refreshing the tab clears them.
  // Demo one-click sign-in is brokered by the server (POST /api/v1/auth/demo-login); no secrets ship in this file.

  const DISCOUNT_THRESHOLD_CENTS = 20000;
  const DISCOUNT_AMOUNT_CENTS = 2000;
  const FREE_SHIPPING_THRESHOLD_CENTS = 9900;
  const SHIPPING_FEE_CENTS = 1000;
  const MAX_TRACES = 25;

  const CROSS_SELL_PRIORITY = [2, 6, 1, 3];

  const PRODUCT_META = {
    1: {
      sku: "SKU-001",
      cat: "peripheral",
      label: "KeyLab 75 无线机械键盘",
      storeName: "KeyLab 75 无线机械键盘",
      spec: "CNC 铝合金框架 · 75% 紧凑配列 · 三模连接",
      storeSpec: "CNC 铝合金框架 · 75% 紧凑配列 · 三模连接",
      img: "/static/assets/prod_1_keyboard.png",
      animImg: "/static/assets/prod_1_turntable.webp",
      highlights: ["6063 CNC 阳极氧化铝机身", "Gasket 软弹结构 · 全键热插拔", "蓝牙 5.1 / 2.4G / Type-C 三模"],
    },
    2: {
      sku: "SKU-002",
      cat: "peripheral",
      label: "AirClick 轻量化无线鼠标",
      storeName: "AirClick 轻量化无线鼠标",
      spec: "人体工学轻量化 · 双模无线 · 金属滚轮",
      storeSpec: "人体工学轻量化 · 双模无线 · 金属滚轮",
      img: "/static/assets/prod_2_mouse.png",
      highlights: ["54g 轻量化人体工学外壳", "精密滚花钛合金金属滚轮", "3395 光学传感器 · 80h 续航"],
    },
    3: {
      sku: "SKU-003",
      cat: "storage",
      label: "TiDrive 1TB 便携固态硬盘",
      storeName: "TiDrive 1TB 便携固态硬盘",
      spec: "拉丝钛合金外壳 · NVMe 高速传输 · USB-C",
      storeSpec: "拉丝钛合金外壳 · NVMe 高速传输 · USB-C",
      img: "/static/assets/prod_3_ssd.png",
      highlights: ["拉丝钛合金一体外壳 · 被动散热", "NVMe 协议 · 读取最高 1050MB/s", "USB 3.2 Gen2 Type-C · 免驱即插即用"],
    },
    4: {
      sku: "SKU-004",
      cat: "accessory",
      label: "DockPro 雷电4 扩展坞",
      storeName: "DockPro 雷电4 扩展坞",
      spec: "多口高速拓展 · 阳极氧化铝机身 · 补货中",
      storeSpec: "多口高速拓展 · 阳极氧化铝机身 · 补货中",
      img: "/static/assets/prod_4_dock.png",
      highlights: ["雷电4 40Gbps 单线直连", "HDMI 2.1 / USB-A / SD 读卡器 12 合 1", "96W PD 反向供电 · 整块铝合金散热"],
    },
    5: {
      sku: "SKU-005",
      cat: "accessory",
      label: "DeskMat 定制精编桌垫",
      storeName: "DeskMat 定制精编桌垫",
      spec: "已停产归档单品",
      storeSpec: "已停产归档单品",
      img: "/static/assets/prod_5_deskmat.png",
      highlights: ["900×400mm 加长精编桌垫", "锁边工艺 · 底部防滑橡胶", "归档单品 · 仅供下架状态演示"],
    },
    6: {
      sku: "SKU-006",
      cat: "accessory",
      label: "Type-C 精密航插理线扣",
      storeName: "Type-C 精密航插理线扣",
      spec: "铝合金磁吸理线 · 限时 ¥0.01 体验装",
      storeSpec: "铝合金磁吸理线 · 限时 ¥0.01 体验装",
      img: "/static/assets/prod_6_cableclip.png",
      highlights: ["CNC 铝合金精密航插外壳", "内置强磁吸附 · 桌沿免胶固定", "限时 ¥0.01 体验装 · 每人限购"],
    },
  };

  const ICONS = {
    plus: ["M12 5v14", "M5 12h14"],
    minus: ["M5 12h14"],
    trash: [
      "M3 6h18",
      "M8 6V4h8v2",
      "M19 6l-1 14H6L5 6",
      "M10 11v6",
      "M14 11v6",
    ],
    bag: [
      "M6 7h12l1.5 13H4.5L6 7z",
      "M9 7a3 3 0 0 1 6 0",
    ],
    check: ["M20 6L9 17l-5-5"],
    checkCircle: ["M22 11.08V12a10 10 0 1 1-5.93-9.14", "M22 4L12 14.01l-3-3"],
    alertTriangle: [
      "M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z",
      "M12 9v4",
      "M12 17h.01",
    ],
    copy: [
      "M9 9h10a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2z",
      "M5 15H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v1",
    ],
    terminal: ["M4 17l6-5-6-5", "M12 19h8"],
    play: ["M6 4l14 8-14 8V4z"],
    shield: ["M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"],
    refresh: [
      "M23 4v6h-6",
      "M20.49 15a9 9 0 1 1-2.12-9.36L23 10",
    ],
    eye: [
      "M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z",
      "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
    ],
    receipt: [
      "M4 2v20l2-1 2 1 2-1 2 1 2-1 2 1 2-1 2 1V2l-2 1-2-1-2 1-2-1-2 1-2-1-2 1-2-1z",
      "M8 7h8",
      "M8 11h8",
      "M8 15h5",
    ],
  };

  const PLAYBOOKS = [
    {
      id: "pb1",
      code: "PB-01",
      expectLabel: "201→200",
      expectTone: "expect-sapphire",
      title: "剧本1：幂等下单重放 (201→200 不重扣库存)",
      desc: "同一 Idempotency-Key 与清单连发两次，断言返回同订单且库存仅扣 1 次。",
    },
    {
      id: "pb2",
      code: "PB-02",
      expectLabel: "预期 409",
      expectTone: "expect-amber",
      title: "剧本2：同 Key 改清单冲突 (预期 409)",
      desc: "先建单占住 Key，再复用同 Key 替换商品清单，验证服务端幂等冲突拦截。",
    },
    {
      id: "pb3",
      code: "PB-03",
      expectLabel: "预期 409",
      expectTone: "expect-rose",
      title: "剧本3：超库存下单拦截 (预期 409)",
      desc: "针对零库存或超库存商品提交下单，断言返回 409 并不生成脏订单。",
    },
    {
      id: "pb4",
      code: "PB-04",
      expectLabel: "预期 403",
      expectTone: "expect-amber",
      title: "剧本4：普通用户越权对账 (预期 403)",
      desc: "使用 student_a Token 请求管理员对账接口，验证 RBAC 角色隔离。",
    },
    {
      id: "pb5",
      code: "PB-05",
      expectLabel: "闭环对账",
      expectTone: "expect-emerald",
      title: "剧本5：下单→支付→全额退款→财务对账闭环",
      desc: "完整走完资金与库存闭环，使用临时管理员 Token 验证账目 100% 守恒后自动吊销，完整保留买家会话。",
    },
  ];

  const QA_DOSSIER = [
    {
      id: "R01",
      prio: "P0",
      domain: "security",
      domainLabel: "安全隔离",
      title: "身份认证与角色隔离",
      cases: "TC-001~008",
      pytestFile: "test_auth_and_permissions.py",
      postman: "02 Auth & Roles",
      playbookCode: "PB-04",
      playbookId: "pb4",
    },
    {
      id: "R02",
      prio: "P0",
      domain: "security",
      domainLabel: "安全隔离",
      title: "跨用户订单归属隔离",
      cases: "TC-009~012",
      pytestFile: "test_auth_and_permissions.py",
      postman: "04 Orders & Ownership",
      playbookCode: "—",
      playbookId: null,
    },
    {
      id: "R03",
      prio: "P0",
      domain: "finance",
      domainLabel: "账目金融",
      title: "计价边界与严格校验",
      cases: "TC-013~022",
      pytestFile: "test_pricing_and_config.py",
      postman: "03 Quote Boundaries",
      playbookCode: "—",
      playbookId: null,
    },
    {
      id: "R04",
      prio: "P0",
      domain: "finance",
      domainLabel: "账目金融",
      title: "订单快照与字符约束",
      cases: "TC-023~025",
      pytestFile: "test_orders_and_state_machine.py",
      postman: "04 Orders & Ownership",
      playbookCode: "—",
      playbookId: null,
    },
    {
      id: "R05",
      prio: "P0",
      domain: "idempotency",
      domainLabel: "幂等并发",
      title: "幂等重放与同键冲突",
      cases: "TC-026~030",
      pytestFile: "test_orders_and_state_machine.py",
      postman: "04 Orders & Ownership",
      playbookCode: "PB-01 / 02",
      playbookNote: "PB-02 覆盖冲突 409",
      playbookId: "pb1",
    },
    {
      id: "R06",
      prio: "P0",
      domain: "idempotency",
      domainLabel: "幂等并发",
      title: "事务原子性与触发器回滚",
      cases: "TC-031~033",
      pytestFile: "test_transactions_and_reconciliation.py",
      postman: "—",
      playbookCode: "PB-03",
      playbookId: "pb3",
    },
    {
      id: "R07",
      prio: "P0",
      domain: "finance",
      domainLabel: "账目金融",
      title: "支付/取消/退款状态机",
      cases: "TC-034~039",
      pytestFile: "test_orders_and_state_machine.py",
      postman: "05 Pay Refund & Cancel",
      playbookCode: "PB-05",
      playbookId: "pb5",
    },
    {
      id: "R08",
      prio: "P0",
      domain: "idempotency",
      domainLabel: "幂等并发",
      title: "MySQL 8 并发竞争验证",
      cases: "TC-040~043",
      pytestFile: "test_mysql_concurrency.py",
      postman: "—",
      playbookCode: "见 MySQL Pytest",
      playbookId: null,
    },
    {
      id: "R09",
      prio: "P0",
      domain: "finance",
      domainLabel: "账目金融",
      title: "只读对账与 10 类异常",
      cases: "TC-044~046",
      pytestFile: "test_transactions_and_reconciliation.py",
      postman: "06 Admin Audit",
      playbookCode: "PB-05",
      playbookId: "pb5",
    },
    {
      id: "R10",
      prio: "P1",
      domain: "security",
      domainLabel: "安全隔离",
      title: "Request-ID 链路与脱敏",
      cases: "TC-047~048",
      pytestFile: "test_auth_and_permissions.py",
      postman: "全集合公共断言",
      playbookCode: "—",
      playbookId: null,
    },
  ];

  const state = {
    view: "storefront",
    token: null,
    user: null,
    products: [],
    quantities: {},
    storeFilter: {
      category: "all",
      search: "",
      inStockOnly: false,
    },
    customerOrders: [],
    expandedReceiptIds: {},
    ordersPage: 1,
    ordersPageSize: 10,
    ordersTotal: 0,
    adminOrdersPage: 1,
    adminOrdersPageSize: 10,
    adminOrdersTotal: 0,
    bagOpen: false,
    bagQuote: null,
    bagQuoteKey: "",
    accountModalOpen: false,
    productModalId: null,
    productModalAnim: false,
    pb5Receipt: null,
    xrayActive: false,
    inspectorOpen: false,
    dossierFilter: "all",
    traces: [],
    lifecycle: { status: null, context: "等待触发订单操作或运行下方演练剧本" },
    playbookResults: {},
    playbookRunningId: null,
    batchRunning: false,
  };

  let svgNamespace = "";
  let bannerTimer = null;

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

  function getSvgNs() {
    if (!svgNamespace) {
      const SVG_NS = $("svg-sprite").namespaceURI;
      svgNamespace = SVG_NS;
    }
    return svgNamespace;
  }

  function createSvgIcon(pathD, size = 16, className = "") {
    const ns = getSvgNs();
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("width", String(size));
    svg.setAttribute("height", String(size));
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.75");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    if (className) svg.setAttribute("class", className);
    const paths = Array.isArray(pathD) ? pathD : [pathD];
    for (const d of paths) {
      const pathEl = document.createElementNS(ns, "path");
      pathEl.setAttribute("d", d);
      svg.appendChild(pathEl);
    }
    return svg;
  }

  function getProductMeta(product) {
    const id = Number(product?.id || 0);
    if (Object.prototype.hasOwnProperty.call(PRODUCT_META, id)) {
      return PRODUCT_META[id];
    }
    const fallbackName = product?.name || "数码配件";
    return {
      sku: `SKU-${String(id).padStart(3, "0")}`,
      cat: "accessory",
      label: fallbackName,
      storeName: fallbackName,
      spec: "严选桌面外设与精密配件",
      storeSpec: "严选桌面外设与精密配件",
      img: "",
      highlights: ["严选桌面外设与精密配件"],
    };
  }

  function getStoreProductName(product) {
    const id = Number(product?.product_id ?? product?.id ?? 0);
    if (Object.prototype.hasOwnProperty.call(PRODUCT_META, id)) {
      return PRODUCT_META[id].storeName;
    }
    return product?.name || "数码配件";
  }

  function createProductSvg(productId, className = "prod-svg") {
    const ns = getSvgNs();
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 240 160");
    svg.setAttribute("class", className);
    svg.setAttribute("role", "img");
    const known = Object.prototype.hasOwnProperty.call(PRODUCT_META, Number(productId));
    const artId = known ? String(productId) : "default";
    svg.setAttribute("aria-label", known ? PRODUCT_META[Number(productId)].storeName : "商品插画");
    const useEl = document.createElementNS(ns, "use");
    useEl.setAttribute("href", `#art-prod-${artId}`);
    svg.appendChild(useEl);
    return svg;
  }

  function createProductVisual(productId, className = "prod-svg", srcOverride = null) {
    const id = Number(productId);
    const known = Object.prototype.hasOwnProperty.call(PRODUCT_META, id);
    const src = srcOverride || (known ? PRODUCT_META[id].img : "");
    if (!src) return createProductSvg(id, className);
    const img = document.createElement("img");
    img.className = className;
    img.setAttribute("loading", "lazy");
    img.setAttribute("decoding", "async");
    img.setAttribute("draggable", "false");
    img.alt = known ? PRODUCT_META[id].storeName : "商品实拍";
    img.src = src;
    img.onerror = () => {
      img.onerror = null;
      if (img.parentNode) img.replaceWith(createProductSvg(id, className));
    };
    return img;
  }

  function el(tag, options, children) {
    const node = document.createElement(tag);
    if (options) {
      if (options.className) node.className = options.className;
      if (options.text !== undefined) node.textContent = String(options.text);
      if (options.type) node.type = options.type;
      if (options.title) node.title = options.title;
      if (options.disabled !== undefined) node.disabled = Boolean(options.disabled);
      if (options.hidden !== undefined) node.hidden = Boolean(options.hidden);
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

  function formatYuan(cents) {
    return `¥${(Number(cents || 0) / 100).toFixed(2)}`;
  }

  function formatCents(cents) {
    const n = Number(cents || 0);
    return `${formatYuan(n)} (${n} 分)`;
  }

  function formatBeijingTime(unixSeconds) {
    if (!unixSeconds) return "-";
    return `${beijingFormatter.format(new Date(Number(unixSeconds) * 1000))} (UTC+8)`;
  }

  function generateKey(prefix = "ui") {
    const ts = Date.now().toString(36);
    const rand = Math.random().toString(36).slice(2, 8);
    return `${prefix}-${ts}-${rand}`;
  }

  function showBanner(kind, message, { autoHideMs = 0 } = {}) {
    if (bannerTimer) {
      clearTimeout(bannerTimer);
      bannerTimer = null;
    }
    const banner = $("global-banner");
    banner.hidden = false;
    banner.className = `banner banner-${kind}`;
    banner.textContent = message;
    if (autoHideMs > 0) {
      bannerTimer = setTimeout(() => {
        bannerTimer = null;
        hideBanner();
      }, autoHideMs);
    }
  }

  function hideBanner() {
    if (bannerTimer) {
      clearTimeout(bannerTimer);
      bannerTimer = null;
    }
    $("global-banner").hidden = true;
  }

  function pulseBagCount() {
    const badge = $("bag-trigger-count");
    if (!badge) return;
    badge.classList.remove("is-pulse");
    void badge.offsetWidth;
    badge.classList.add("is-pulse");
    setTimeout(() => badge.classList.remove("is-pulse"), 420);
  }

  /* ---------- Dual-View Navigation, Bag Drawer & Account Modal ---------- */

  function switchView(targetView) {
    const next = targetView === "qa" ? "qa" : "storefront";
    state.view = next;
    const isStore = next === "storefront";
    document.body.classList.toggle("mode-storefront", isStore);

    $("view-storefront").hidden = !isStore;
    $("view-qa").hidden = isStore;

    const tabStore = $("tab-storefront");
    const tabQa = $("tab-qa");
    tabStore.classList.toggle("is-active", isStore);
    tabStore.setAttribute("aria-selected", String(isStore));
    tabQa.classList.toggle("is-active", !isStore);
    tabQa.setAttribute("aria-selected", String(!isStore));

    $("bag-trigger-btn").hidden = !isStore;
    if (!isStore && state.bagOpen) {
      closeBagDrawer();
    }

    renderSessionBadge();
    hideBanner();
    if (isStore) {
      renderStorefrontProducts();
      renderStorefrontOrders();
    } else {
      renderAdminSwitchHint();
      renderProducts();
      renderPlaybooks();
      renderDossier();
    }
    window.scrollTo(0, 0);
  }

  function openBagDrawer() {
    state.bagOpen = true;
    $("bag-drawer-backdrop").hidden = false;
    $("bag-drawer").hidden = false;
    renderBagDrawer();
  }

  function closeBagDrawer() {
    state.bagOpen = false;
    $("bag-drawer-backdrop").hidden = true;
    $("bag-drawer").hidden = true;
  }

  /* ---------- Product Quick-View Modal ---------- */

  function openProductModal(productId) {
    state.productModalId = Number(productId);
    state.productModalAnim = false;
    $("product-modal-backdrop").hidden = false;
    $("product-modal").hidden = false;
    renderProductModal();
    const closeBtn = $("product-modal-close");
    if (closeBtn) closeBtn.focus();
  }

  function closeProductModal() {
    state.productModalId = null;
    state.productModalAnim = false;
    $("product-modal-backdrop").hidden = true;
    $("product-modal").hidden = true;
    clearNode($("product-modal-body"));
  }

  function renderProductModal() {
    const body = $("product-modal-body");
    if (!body || state.productModalId === null) return;
    const p = state.products.find((x) => Number(x.id) === state.productModalId);
    if (!p) {
      closeProductModal();
      return;
    }
    const active = document.activeElement;
    const focusKey = active && active.getAttribute ? active.getAttribute("data-pm-key") : null;
    clearNode(body);

    const meta = getProductMeta(p);
    const storeName = getStoreProductName(p);
    const qty = Number(state.quantities[p.id] || 0);
    const soldOut = p.stock <= 0;
    const maxCap = Math.min(99, Math.max(0, p.stock));
    const hasAnim = Boolean(meta.animImg);
    const showAnim = hasAnim && state.productModalAnim;

    const stage = el("div", { className: "pm-stage" });
    stage.appendChild(createProductVisual(p.id, "pm-stage-img", showAnim ? meta.animImg : meta.img));
    if (soldOut) {
      stage.appendChild(el("span", { className: "prod-soldout-tag", text: "暂时缺货" }));
    }
    const mediaChildren = [stage];
    if (hasAnim) {
      const toggle = el(
        "button",
        {
          type: "button",
          className: "btn btn-secondary btn-sm pm-toggle-btn",
          attrs: { "data-pm-key": "toggle", "data-testid": "product-modal-toggle", "aria-pressed": String(showAnim) },
        },
        [createSvgIcon(showAnim ? ICONS.eye : ICONS.play, 14), showAnim ? "当前：动态光影 · 切回静态" : "切换：动态光影检视"]
      );
      toggle.addEventListener("click", () => {
        state.productModalAnim = !state.productModalAnim;
        renderProductModal();
      });
      mediaChildren.push(toggle);
    }

    const bullets = (meta.highlights || []).map((text) =>
      el("li", { className: "pm-bullet" }, [createSvgIcon(ICONS.checkCircle, 15), el("span", { text })])
    );

    let actionEl;
    if (soldOut) {
      actionEl = el("button", {
        type: "button",
        className: "btn btn-secondary pm-add-btn",
        text: "暂时缺货",
        disabled: true,
      });
    } else if (qty === 0) {
      actionEl = el(
        "button",
        {
          type: "button",
          className: "btn btn-primary pm-add-btn",
          attrs: { "data-pm-key": "add", "data-testid": `modal-add-to-bag-${p.id}` },
        },
        [createSvgIcon(ICONS.plus, 15), "加入购物袋"]
      );
      actionEl.addEventListener("click", () => applyCartQuantity(p.id, 1, { pulseBag: true }));
    } else {
      const minusBtn = el(
        "button",
        {
          type: "button",
          className: "qty-step-btn",
          title: "减少数量",
          attrs: { "data-pm-key": "minus", "aria-label": `减少 ${storeName} 数量` },
        },
        [createSvgIcon(ICONS.minus, 14)]
      );
      const plusBtn = el(
        "button",
        {
          type: "button",
          className: "qty-step-btn",
          title: "增加数量",
          disabled: qty >= maxCap,
          attrs: { "data-pm-key": "plus", "aria-label": `增加 ${storeName} 数量` },
        },
        [createSvgIcon(ICONS.plus, 14)]
      );
      minusBtn.addEventListener("click", () => applyCartQuantity(p.id, qty - 1));
      plusBtn.addEventListener("click", () => {
        if (qty < maxCap) applyCartQuantity(p.id, qty + 1, { pulseBag: true });
      });
      actionEl = el(
        "div",
        { className: "qty-stepper pm-stepper", attrs: { "data-testid": `modal-qty-${p.id}` } },
        [minusBtn, el("span", { className: "qty-val mono", text: String(qty) }), plusBtn]
      );
    }

    const info = el("div", { className: "pm-info" }, [
      el("div", { className: "pm-meta-row" }, [
        el("span", { className: "prod-sku mono", text: meta.sku }),
        stockPillStore(p.stock),
      ]),
      el("h2", { className: "pm-title", attrs: { id: "product-modal-title" }, text: storeName }),
      el("p", { className: "pm-spec", text: meta.storeSpec }),
      el("div", { className: "pm-price mono", text: formatYuan(p.price_cents) }),
      el("ul", { className: "pm-bullets" }, bullets),
      el("div", { className: "pm-promo" }, [
        createSvgIcon(ICONS.shield, 14),
        el("span", { text: "满 ¥99 免运费 · 满 ¥200 立减 ¥20" }),
      ]),
      el("div", { className: "pm-action-row" }, [actionEl]),
    ]);

    body.appendChild(el("div", { className: "pm-media" }, mediaChildren));
    body.appendChild(info);

    if (focusKey) {
      const again = body.querySelector(`[data-pm-key="${focusKey}"]`);
      if (again && !again.disabled) again.focus();
    }
  }

  function openAccountModal() {
    state.accountModalOpen = true;
    renderAccountCurrentInfo();
    $("account-modal-backdrop").hidden = false;
    $("account-modal").hidden = false;
  }

  function closeAccountModal() {
    state.accountModalOpen = false;
    $("account-modal-backdrop").hidden = true;
    $("account-modal").hidden = true;
  }

  function renderAccountCurrentInfo() {
    const box = $("account-current-info");
    if (!box) return;
    if (!state.token || !state.user) {
      box.textContent = "当前状态：未登录（浏览模式）。请选择演示账号一键登录体验。";
      return;
    }
    const roleLabel = state.user.role === "admin" ? "管理员 · 只读审计视角" : "普通买家 · 选购与下单视角";
    box.textContent = `当前已登录：${state.user.username}（${roleLabel}）`;
  }

  function setInspectorOpen(open) {
    state.inspectorOpen = Boolean(open);
    $("inspector-drawer").hidden = !state.inspectorOpen;
    $("inspector-fab").setAttribute("aria-expanded", String(state.inspectorOpen));
  }

  function toggleXray() {
    state.xrayActive = !state.xrayActive;
    document.body.classList.toggle("xray-active", state.xrayActive);
    const btn = $("xray-toggle-btn");
    btn.classList.toggle("is-active", state.xrayActive);
    btn.setAttribute("aria-pressed", String(state.xrayActive));
    showBanner(
      state.xrayActive ? "warn" : "ok",
      state.xrayActive
        ? "已开启 DOM X-Ray 透视：界面已标注所有 data-testid 定位锚点。"
        : "已关闭 DOM X-Ray 透视。",
      { autoHideMs: 3800 }
    );
  }

  /* ---------- Lifecycle State Machine ---------- */

  function setLifecycle(status, contextText) {
    state.lifecycle = { status, context: contextText };
    renderLifecycle();
  }

  function renderLifecycle() {
    const stepper = $("lifecycle-stepper");
    const context = $("lifecycle-context");
    if (!stepper || !context) return;

    const current = state.lifecycle.status;
    context.textContent = state.lifecycle.context;

    const completedNodes = new Set();
    const completedEdges = new Set();
    if (current === "paid") {
      completedNodes.add("pending");
      completedEdges.add("pending-paid");
    } else if (current === "refunded") {
      completedNodes.add("pending");
      completedNodes.add("paid");
      completedEdges.add("pending-paid");
      completedEdges.add("paid-refunded");
    } else if (current === "cancelled") {
      completedNodes.add("pending");
    }

    for (const node of stepper.querySelectorAll(".step-node")) {
      const nodeState = node.getAttribute("data-state");
      node.classList.toggle("is-active", nodeState === current);
      node.classList.toggle("is-completed", completedNodes.has(nodeState) && nodeState !== current);
    }
    for (const edge of stepper.querySelectorAll(".step-connector")) {
      const edgeKey = edge.getAttribute("data-edge");
      edge.classList.toggle("is-completed", completedEdges.has(edgeKey));
    }
  }

  /* ---------- Trace Sanitization, cURL Builder & Inspector ---------- */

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

  function sanitizeHeaders(headersObj) {
    const clean = {};
    for (const [k, v] of Object.entries(headersObj || {})) {
      const lower = k.toLowerCase();
      if (lower === "authorization") {
        clean[k] = "Bearer <TOKEN>";
      } else if (lower === "x-orderlab-token") {
        clean[k] = "<TOKEN>";
      } else {
        clean[k] = String(v);
      }
    }
    return clean;
  }

  function shellEscapeSingle(str) {
    return String(str).replace(/'/g, "'\\''");
  }

  function buildCurlCommand(item) {
    const url = `${window.location.origin}${item.path}`;
    const parts = [`curl -X ${item.method} '${shellEscapeSingle(url)}'`];
    const hdrs = item.reqHeaders || {};
    for (const [k, v] of Object.entries(hdrs)) {
      parts.push(`-H '${shellEscapeSingle(`${k}: ${v}`)}'`);
    }
    if (item.reqBody !== undefined && item.reqBody !== null) {
      const jsonBody = JSON.stringify(sanitizeTraceData(item.reqBody));
      parts.push(`-d '${shellEscapeSingle(jsonBody)}'`);
    }
    return parts.join(" ");
  }

  function addTrace(entry) {
    state.traces.unshift(entry);
    if (state.traces.length > MAX_TRACES) {
      state.traces.length = MAX_TRACES;
    }
    renderTraces();
  }

  async function copyTextSafe(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (_err) {
        // Fallback below
      }
    }
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "readonly");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } finally {
      document.body.removeChild(ta);
    }
    return ok;
  }

  function flashCopyButton(btn, defaultLabel, copiedLabel) {
    btn.classList.add("is-copied");
    const labelEl = btn.querySelector(".copy-btn-label");
    if (labelEl) {
      labelEl.textContent = copiedLabel;
    } else {
      btn.textContent = copiedLabel;
    }
    setTimeout(() => {
      btn.classList.remove("is-copied");
      if (labelEl) {
        labelEl.textContent = defaultLabel;
      } else {
        btn.textContent = defaultLabel;
      }
    }, 1400);
  }

  function renderTraces() {
    const container = $("inspector-list");
    const countBadge = $("inspector-count-badge");
    const lastDot = $("inspector-last-dot");

    if (countBadge) {
      countBadge.textContent = String(state.traces.length);
    }
    if (lastDot) {
      let dotTone = "";
      if (state.traces.length > 0) {
        const latestStatus = Number(state.traces[0].status || 0);
        if (latestStatus >= 200 && latestStatus < 300) {
          dotTone = "is-ok";
        } else if (latestStatus >= 400 && latestStatus < 500) {
          dotTone = "is-warn";
        } else {
          dotTone = "is-err";
        }
      }
      lastDot.className = dotTone ? `inspector-dot ${dotTone}` : "inspector-dot";
    }

    clearNode(container);
    if (state.traces.length === 0) {
      container.appendChild(el("div", { className: "inspector-empty", text: "尚无请求记录。" }));
      return;
    }

    for (const item of state.traces) {
      const details = el("details", { className: "inspector-item" });
      const methodClass = item.method === "GET" ? "method-get" : "method-post";
      let statusClass = "status-err";
      if (item.status >= 200 && item.status < 300) {
        statusClass = "status-2xx";
      } else if (item.status === 403 || item.status === 409) {
        statusClass = "status-403";
      }

      const copyReqBtn = el(
        "button",
        {
          type: "button",
          className: "copy-reqid-btn",
          disabled: !item.requestId || item.requestId === "-",
        },
        [
          createSvgIcon(ICONS.copy, 12),
          el("span", { className: "copy-btn-label", text: "复制 Req-ID" }),
        ]
      );
      copyReqBtn.addEventListener("click", async (evt) => {
        evt.preventDefault();
        evt.stopPropagation();
        try {
          const ok = await copyTextSafe(item.requestId);
          if (ok) flashCopyButton(copyReqBtn, "复制 Req-ID", "已复制");
        } catch (_err) {
          showBanner("warn", `当前环境无法自动复制，请手动记录 X-Request-ID：${item.requestId}`, { autoHideMs: 3800 });
        }
      });

      const copyCurlBtn = el(
        "button",
        {
          type: "button",
          className: "copy-curl-btn",
        },
        [
          createSvgIcon(ICONS.terminal, 12),
          el("span", { className: "copy-btn-label", text: "复制 cURL" }),
        ]
      );
      copyCurlBtn.addEventListener("click", async (evt) => {
        evt.preventDefault();
        evt.stopPropagation();
        const curlCmd = buildCurlCommand(item);
        try {
          const ok = await copyTextSafe(curlCmd);
          if (ok) flashCopyButton(copyCurlBtn, "复制 cURL", "已复制");
        } catch (_err) {
          showBanner("warn", "当前环境无法自动复制 cURL 命令。", { autoHideMs: 3800 });
        }
      });

      const summary = el("summary", { className: "inspector-summary" }, [
        el("span", { className: `http-method ${methodClass}`, text: item.method }),
        el("span", { className: `http-status ${statusClass}`, text: String(item.status || "ERR") }),
        el("span", { className: "mono trace-path", text: item.path }),
        el("span", { className: "mono trace-reqid", text: `req_id=${item.requestId || "-"}` }),
        copyReqBtn,
        copyCurlBtn,
        el("span", { className: "mono trace-duration", text: `${item.durationMs} ms` }),
      ]);

      const detailObj = {
        request_headers: item.reqHeaders || {},
        ...(item.reqBody !== undefined && item.reqBody !== null
          ? { request_body: sanitizeTraceData(item.reqBody) }
          : {}),
        response: sanitizeTraceData(item.payload),
      };
      const pre = el("pre", {
        className: "inspector-pre",
        text: JSON.stringify(detailObj, null, 2),
      });
      details.appendChild(summary);
      details.appendChild(pre);
      container.appendChild(details);
    }
  }

  /* ---------- Network Client ---------- */

  async function apiFetch(method, path, options = {}) {
    const {
      body = undefined,
      headers = {},
      button = null,
      suppressAuthReset = false,
      tokenOverride = null,
      omitAuth = false,
    } = options;
    const reqHeaders = { ...headers };
    const isLocalDirect =
      window.location.hostname === "127.0.0.1" ||
      window.location.hostname === "localhost" ||
      window.location.hostname === "::1";
    const authToken = omitAuth ? null : (tokenOverride || state.token);
    if (authToken) {
      reqHeaders["X-OrderLab-Token"] = authToken;
      if (isLocalDirect) {
        reqHeaders.Authorization = tokenOverride ? "Bearer " + tokenOverride : `Bearer ${state.token}`;
      }
    }
    let serializedBody = undefined;
    if (body !== undefined) {
      reqHeaders["Content-Type"] = "application/json";
      serializedBody = JSON.stringify(body);
    }
    const safeReqHeaders = sanitizeHeaders(reqHeaders);

    let originalNodes = null;
    if (button) {
      button.disabled = true;
      originalNodes = Array.from(button.childNodes);
      clearNode(button);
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

      addTrace({
        method,
        path,
        status: response.status,
        requestId,
        durationMs,
        reqHeaders: safeReqHeaders,
        reqBody: body !== undefined ? sanitizeTraceData(body) : null,
        payload,
      });

      if (response.status === 401 && state.token && !suppressAuthReset && !tokenOverride) {
        state.token = null;
        state.user = null;
        state.customerOrders = [];
        syncAuthUI();
      }
      return { ok: response.ok, status: response.status, requestId, data: payload };
    } catch (err) {
      const durationMs = Math.round(performance.now() - started);
      addTrace({
        method,
        path,
        status: 0,
        requestId: "-",
        durationMs,
        reqHeaders: safeReqHeaders,
        reqBody: body !== undefined ? sanitizeTraceData(body) : null,
        payload: { error: String(err) },
      });
      showBanner("error", `网络请求失败：${String(err)}`);
      return { ok: false, status: 0, requestId: "-", data: null };
    } finally {
      if (button && originalNodes) {
        button.disabled = false;
        clearNode(button);
        for (const n of originalNodes) {
          button.appendChild(n);
        }
      }
    }
  }

  /* ---------- Pills & Formatting Helpers ---------- */

  function statusPillQa(status) {
    const labels = {
      pending: "pending（待支付）",
      paid: "paid（已支付）",
      cancelled: "cancelled（已取消）",
      refunded: "refunded（已退款）",
    };
    return el("span", { className: `pill pill-${status}`, text: labels[status] || status });
  }

  function statusPillStore(status) {
    const labels = {
      pending: "待支付",
      paid: "已支付",
      cancelled: "已取消",
      refunded: "已退款",
    };
    return el("span", { className: `pill pill-${status}`, text: labels[status] || status });
  }

  function stockPillQa(stock) {
    if (stock <= 0) return el("span", { className: "pill pill-error mono", text: "0 · 缺货" });
    if (stock <= 10) return el("span", { className: "pill pill-warn mono", text: `${stock} · 低库存` });
    return el("span", { className: "pill pill-ok mono", text: `${stock} · 充足` });
  }

  function stockPillStore(stock) {
    if (stock <= 0) return el("span", { className: "pill pill-neutral", text: "暂时缺货" });
    if (stock <= 10) return el("span", { className: "pill pill-warn", text: `仅剩 ${stock} 件` });
    return el("span", { className: "pill pill-ok", text: "现货速发" });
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

  function formatStoreErrorMessage(res) {
    if (res.status === 409) return "部分商品库存已变动或暂时缺货，已为你刷新最新库存。";
    if (res.status === 401) return "请先登录买家账号后再继续操作。";
    if (res.status === 403) return "当前账号无权执行该操作，请切换为买家账号。";
    if (res.data && res.data.message) return res.data.message;
    return "操作未完成，请稍后重试。";
  }

  /* ---------- Shared Cart Metrics & Promo Bar Builder ---------- */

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

  function buildCartSignature() {
    return selectedItems()
      .map((i) => `${i.product_id}:${i.quantity}`)
      .join(",");
  }

  function invalidateBagQuoteIfChanged() {
    if (state.bagQuote && state.bagQuoteKey !== buildCartSignature()) {
      state.bagQuote = null;
      state.bagQuoteKey = "";
    }
  }

  function computeCartMetrics() {
    let totalCount = 0;
    let subtotalCents = 0;
    const lines = [];
    for (const p of state.products) {
      const qty = Number(state.quantities[p.id] || 0);
      if (Number.isInteger(qty) && qty > 0) {
        const lineTotal = qty * Number(p.price_cents || 0);
        totalCount += qty;
        subtotalCents += lineTotal;
        lines.push({ product: p, qty, lineTotalCents: lineTotal });
      }
    }
    const discountCents = subtotalCents >= DISCOUNT_THRESHOLD_CENTS ? DISCOUNT_AMOUNT_CENTS : 0;
    const afterDiscount = subtotalCents - discountCents;
    const freeShipHit = subtotalCents > 0 && afterDiscount >= FREE_SHIPPING_THRESHOLD_CENTS;
    const discountHit = discountCents > 0;
    const shippingCents = subtotalCents === 0 ? 0 : (freeShipHit ? 0 : SHIPPING_FEE_CENTS);
    const pct = Math.min(100, Math.round((subtotalCents / DISCOUNT_THRESHOLD_CENTS) * 1000) / 10);
    return {
      lines,
      totalCount,
      subtotalCents,
      discountCents,
      afterDiscount,
      freeShipHit,
      discountHit,
      shippingCents,
      estimatedTotalCents: subtotalCents === 0 ? 0 : afterDiscount + shippingCents,
      pct,
    };
  }

  function populatePromoBox(box, metrics) {
    if (!box) return;
    clearNode(box);

    let headline = "满 ¥200 减 ¥20 · 满 ¥99 免 ¥10 运费";
    if (metrics.subtotalCents === 0) {
      headline = "选购商品后实时计算满减与免运费进度";
    } else if (metrics.discountHit && metrics.freeShipHit) {
      headline = "已同时解锁：满 ¥200 减 ¥20 + 折后满 ¥99 免 ¥10 运费";
    } else if (metrics.freeShipHit) {
      const gap = DISCOUNT_THRESHOLD_CENTS - metrics.subtotalCents;
      headline = `已享免运费！再凑 ${formatYuan(gap)} 即可满 ¥200 减 ¥20`;
    } else {
      const gapShip = FREE_SHIPPING_THRESHOLD_CENTS - metrics.afterDiscount;
      headline = `再凑 ${formatYuan(gapShip)} 即享折后满 ¥99 免 ¥10 运费`;
    }

    box.className = metrics.discountHit && metrics.freeShipHit ? "promo-card is-unlocked" : "promo-card";
    box.appendChild(
      el("div", { className: "promo-top" }, [
        el("span", { className: "promo-headline", text: headline }),
        el("span", { className: "promo-subtotal mono", text: `小计 ${formatYuan(metrics.subtotalCents)}` }),
      ])
    );

    const fill = el("div", { className: "promo-fill" });
    fill.style.width = `${metrics.pct}%`;

    const pinShip = el("span", {
      className: `promo-pin promo-pin-ship${metrics.freeShipHit ? " is-hit" : ""}`,
      title: "满 ¥99 免 ¥10 运费",
    });
    const pinDisc = el("span", {
      className: `promo-pin promo-pin-disc${metrics.discountHit ? " is-hit" : ""}`,
      title: "满 ¥200 减 ¥20",
    });

    box.appendChild(el("div", { className: "promo-track" }, [fill, pinShip, pinDisc]));
    box.appendChild(
      el("div", { className: "promo-milestones mono" }, [
        el("span", { text: "¥0" }),
        el("span", {
          className: `promo-chip${metrics.freeShipHit ? " is-hit" : ""}`,
          text: `${metrics.freeShipHit ? "已达" : "未达"} 满 ¥99 免运费`,
        }),
        el("span", {
          className: `promo-chip${metrics.discountHit ? " is-hit" : ""}`,
          text: `${metrics.discountHit ? "已达" : "未达"} 满 ¥200 减 ¥20`,
        }),
      ])
    );
  }

  function applyCartQuantity(productId, nextQty, options = {}) {
    const { skipQaTable = false, pulseBag = false } = options;
    const clamped = Math.max(0, Math.min(99, Math.trunc(Number(nextQty) || 0)));
    const prev = Number(state.quantities[productId] || 0);
    state.quantities[productId] = clamped;
    invalidateBagQuoteIfChanged();
    syncCartUI({ skipQaTable, pulseBag: pulseBag && clamped > prev });
  }

  function syncCartUI(options = {}) {
    const { skipQaTable = false, pulseBag = false } = options;
    renderCartAndPromo();
    renderStorefrontProducts();
    if (!skipQaTable) {
      renderProducts();
    }
    if (state.bagOpen) {
      renderBagDrawer();
    } else {
      const headerCount = $("bag-header-count");
      if (headerCount) {
        headerCount.textContent = `${computeCartMetrics().totalCount} 件`;
      }
    }
    if (state.productModalId !== null) {
      renderProductModal();
    }
    if (pulseBag) {
      pulseBagCount();
    }
  }

  function renderCartAndPromo() {
    const metrics = computeCartMetrics();

    const qaCartBadge = $("cart-count-badge");
    if (qaCartBadge) {
      qaCartBadge.textContent = `已选 ${metrics.totalCount} 件 · 预估 ${formatYuan(metrics.estimatedTotalCents)}`;
    }
    const bagTriggerCount = $("bag-trigger-count");
    if (bagTriggerCount) {
      bagTriggerCount.textContent = String(metrics.totalCount);
    }
    const bagHeaderCount = $("bag-header-count");
    if (bagHeaderCount) {
      bagHeaderCount.textContent = `${metrics.totalCount} 件`;
    }

    populatePromoBox($("promo-progress-box"), metrics);
  }

  /* ---------- View 1: Storefront Catalog & Filters ---------- */

  function getFilteredStoreProducts() {
    const cat = state.storeFilter.category;
    const kw = state.storeFilter.search.trim().toLowerCase();
    const onlyInStock = state.storeFilter.inStockOnly;

    return state.products.filter((p) => {
      if (p.active === false) return false;
      const meta = getProductMeta(p);
      if (cat !== "all" && meta.cat !== cat) return false;
      if (onlyInStock && p.stock <= 0) return false;
      if (kw) {
        const hay = `${meta.storeName} ${p.name || ""} ${meta.sku} ${meta.storeSpec}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }

  function renderStorefrontProducts() {
    const grid = $("store-product-grid");
    if (!grid) return;
    clearNode(grid);

    const items = getFilteredStoreProducts();
    if (items.length === 0) {
      const resetBtn = el("button", {
        type: "button",
        className: "btn btn-secondary btn-sm",
        text: "重置筛选条件",
      });
      resetBtn.addEventListener("click", () => {
        state.storeFilter = { category: "all", search: "", inStockOnly: false };
        $("store-search-input").value = "";
        $("store-instock-only").checked = false;
        syncCategoryButtons();
        renderStorefrontProducts();
      });
      grid.appendChild(
        el("div", { className: "store-empty-card" }, [
          el("p", { text: "没有符合当前筛选条件的商品。" }),
          resetBtn,
        ])
      );
      return;
    }

    for (const p of items) {
      const meta = getProductMeta(p);
      const storeName = getStoreProductName(p);
      const qty = Number(state.quantities[p.id] || 0);
      const soldOut = p.stock <= 0;
      const maxCap = Math.min(99, Math.max(0, p.stock));

      const stageChildren = [createProductVisual(p.id, "prod-svg")];
      if (soldOut) {
        stageChildren.push(el("span", { className: "prod-soldout-tag", text: "暂时缺货" }));
      }
      stageChildren.push(
        el("span", { className: "prod-quick-cue" }, [createSvgIcon(ICONS.eye, 13), "详情预览"])
      );

      let actionEl;
      if (soldOut) {
        actionEl = el("button", {
          type: "button",
          className: "btn btn-secondary btn-sm prod-add-btn",
          text: "暂时缺货",
          disabled: true,
        });
      } else if (qty === 0) {
        actionEl = el(
          "button",
          {
            type: "button",
            className: "btn btn-primary btn-sm prod-add-btn",
            attrs: { "data-testid": `add-to-bag-${p.id}` },
          },
          [createSvgIcon(ICONS.plus, 14), "加入购物袋"]
        );
        actionEl.addEventListener("click", () => {
          applyCartQuantity(p.id, 1, { pulseBag: true });
        });
      } else {
        const minusBtn = el(
          "button",
          {
            type: "button",
            className: "qty-step-btn",
            title: "减少数量",
            attrs: { "aria-label": `减少 ${storeName} 数量` },
          },
          [createSvgIcon(ICONS.minus, 13)]
        );
        const plusBtn = el(
          "button",
          {
            type: "button",
            className: "qty-step-btn",
            title: "增加数量",
            disabled: qty >= maxCap,
            attrs: { "aria-label": `增加 ${storeName} 数量` },
          },
          [createSvgIcon(ICONS.plus, 13)]
        );
        minusBtn.addEventListener("click", () => applyCartQuantity(p.id, qty - 1));
        plusBtn.addEventListener("click", () => {
          if (qty < maxCap) applyCartQuantity(p.id, qty + 1, { pulseBag: true });
        });
        actionEl = el(
          "div",
          {
            className: "qty-stepper",
            attrs: { "data-testid": `add-to-bag-${p.id}` },
          },
          [minusBtn, el("span", { className: "qty-val mono", text: String(qty) }), plusBtn]
        );
      }

      const stageEl = el("div", {
        className: "prod-stage is-clickable",
        title: "查看商品详情",
        attrs: { role: "button", tabindex: "0", "aria-label": `详情预览：${storeName}`, "data-testid": `prod-stage-${p.id}` },
      }, stageChildren);
      const titleEl = el("h3", { className: "prod-title is-clickable", text: storeName, attrs: { "data-testid": `prod-title-${p.id}` } });
      stageEl.addEventListener("click", () => openProductModal(p.id));
      stageEl.addEventListener("keydown", (evt) => {
        if (evt.key === "Enter" || evt.key === " ") {
          evt.preventDefault();
          openProductModal(p.id);
        }
      });
      titleEl.addEventListener("click", () => openProductModal(p.id));

      const card = el(
        "article",
        { className: `prod-card${soldOut ? " is-soldout" : ""}` },
        [
          el("div", { className: "prod-card-top" }, [
            el("span", { className: "prod-sku mono", text: meta.sku }),
            stockPillStore(p.stock),
          ]),
          stageEl,
          el("div", { className: "prod-body" }, [
            titleEl,
            el("p", { className: "prod-spec", text: meta.storeSpec }),
          ]),
          el("div", { className: "prod-foot" }, [
            el("span", { className: "prod-price mono", text: formatYuan(p.price_cents) }),
            actionEl,
          ]),
        ]
      );
      grid.appendChild(card);
    }

    if (
      state.storeFilter.category === "all" &&
      !state.storeFilter.search.trim() &&
      !state.storeFilter.inStockOnly &&
      items.length === 5
    ) {
      const promiseItems = [
        "满 ¥99 包邮 · 满 ¥200 立减 ¥20",
        "整数分精准计价 · 下单快照防篡改",
        "未支付秒取消 · 已支付支持全额退",
      ].map((text) =>
        el("li", { className: "promise-item" }, [
          createSvgIcon(ICONS.checkCircle, 15),
          el("span", { text }),
        ])
      );
      grid.appendChild(
        el("article", { className: "store-promise-card" }, [
          el("span", { className: "promise-eyebrow", text: "ORDERLAB GUARANTEE" }),
          el("h3", { className: "promise-title", text: "安心下单与透明履约承诺" }),
          el("ul", { className: "promise-list" }, promiseItems),
          el("p", { className: "promise-foot", text: "演示环境 · 无真实扣款" }),
        ])
      );
    }
  }

  function syncCategoryButtons() {
    const bar = $("store-category-bar");
    if (!bar) return;
    for (const btn of bar.querySelectorAll("button")) {
      const cat = btn.getAttribute("data-category") || btn.getAttribute("data-cat") || "";
      btn.classList.toggle("is-active", cat === state.storeFilter.category);
    }
  }

  /* ---------- View 1: Consumer Order History Cards ---------- */

  function buildOrderProgressBar(status) {
    if (status === "cancelled") {
      return el("div", { className: "order-progress" }, [
        el("span", { className: "order-step is-done", text: "已下单" }),
        el("span", { className: "order-step is-cancelled is-active", text: "已取消" }),
      ]);
    }
    const step1Class = status === "pending" ? "order-step is-active" : "order-step is-done";
    const step2Class =
      status === "paid"
        ? "order-step is-active"
        : status === "refunded"
          ? "order-step is-done"
          : "order-step";
    const step3Class = status === "refunded" ? "order-step is-active" : "order-step";

    return el("div", { className: "order-progress" }, [
      el("span", { className: step1Class, text: "已下单" }),
      el("span", { className: step2Class, text: "已支付" }),
      el("span", { className: step3Class, text: "已退款" }),
    ]);
  }

  function buildInlineReceipt(order) {
    const rows = (order.items || []).map((item) =>
      el("div", { className: "bag-summary-rows mono" }, [
        el("span", { text: `${getStoreProductName(item)} × ${item.quantity}（单价 ${formatYuan(item.unit_price_cents)}）` }),
        el("span", { text: formatYuan(item.line_total_cents) }),
      ])
    );

    const totals = [
      el("div", { className: "bag-summary-rows mono" }, [
        el("span", { text: "商品小计" }),
        el("span", { text: formatYuan(order.subtotal_cents) }),
      ]),
    ];
    if (Number(order.discount_cents || 0) > 0) {
      totals.push(
        el("div", { className: "bag-summary-rows mono" }, [
          el("span", { text: "满减优惠" }),
          el("span", { className: "summary-discount", text: `- ${formatYuan(order.discount_cents)}` }),
        ])
      );
    }
    totals.push(
      el("div", { className: "bag-summary-rows mono" }, [
        el("span", { text: "运费" }),
        el("span", { text: Number(order.shipping_cents || 0) === 0 ? "免运费" : formatYuan(order.shipping_cents) }),
      ]),
      el("div", { className: "bag-summary-rows mono summary-grand" }, [
        el("span", { text: "实付总额" }),
        el("span", { text: formatYuan(order.total_cents) }),
      ])
    );

    return el("div", { className: "order-inline-receipt" }, [
      el("div", { className: "hint-sm mono", text: `下单时间：${formatBeijingTime(order.created_at)}` }),
      ...rows,
      ...totals,
    ]);
  }

  function handleBuyAgain(order) {
    const items = order.items || [];
    if (items.length === 0) return;
    let added = 0;
    const notes = [];
    for (const item of items) {
      const displayName = getStoreProductName(item);
      const prod = state.products.find((p) => p.id === item.product_id && p.active !== false);
      if (!prod || prod.stock <= 0) {
        notes.push(`${displayName}暂时缺货`);
        continue;
      }
      const current = Number(state.quantities[prod.id] || 0);
      const maxCap = Math.min(99, prod.stock);
      const desired = current + Number(item.quantity || 1);
      const next = Math.min(maxCap, desired);
      if (next > current) {
        state.quantities[prod.id] = next;
        added += next - current;
        if (desired > maxCap) {
          notes.push(`${displayName}已按当前库存上限加购`);
        }
      } else {
        notes.push(`${displayName}已达库存上限`);
      }
    }
    invalidateBagQuoteIfChanged();
    syncCartUI({ pulseBag: added > 0 });
    openBagDrawer();
    if (added > 0) {
      const suffix = notes.length > 0 ? `（${notes.join("，")}）` : "";
      showBanner("ok", `已将 ${added} 件商品重新加入购物袋${suffix}`, { autoHideMs: 3800 });
    } else {
      showBanner("warn", `暂无法再次购买：${notes.join("，") || "对应商品当前缺货"}`, { autoHideMs: 3800 });
    }
  }

  function renderStorefrontOrders() {
    const guestEl = $("store-orders-guest");
    const adminEl = $("store-orders-admin-note");
    const contentEl = $("store-orders-content");
    const listEl = $("store-orders-list");
    if (!guestEl || !adminEl || !contentEl || !listEl) return;

    const loggedIn = Boolean(state.token && state.user);
    const role = state.user?.role || null;

    guestEl.hidden = loggedIn;
    adminEl.hidden = role !== "admin";
    contentEl.hidden = role !== "customer";
    if (role !== "customer") return;

    const maxPage = Math.max(1, Math.ceil(state.ordersTotal / state.ordersPageSize));
    $("store-orders-page-info").textContent = `第 ${state.ordersPage} / ${maxPage} 页（共 ${state.ordersTotal} 笔）`;
    $("store-orders-prev-btn").disabled = state.ordersPage <= 1;
    $("store-orders-next-btn").disabled = state.ordersPage >= maxPage;

    clearNode(listEl);
    if (state.customerOrders.length === 0) {
      listEl.appendChild(
        el("div", { className: "store-empty-card" }, [
          el("p", { text: "还没有下单记录，挑选心仪的桌面外设开启第一笔订单吧。" }),
        ])
      );
      return;
    }

    for (const order of state.customerOrders) {
      const thumbStrip = el("div", { className: "order-thumb-strip" });
      for (const item of (order.items || []).slice(0, 4)) {
        thumbStrip.appendChild(
          el("div", { className: "order-mini-thumb", title: getStoreProductName(item) }, [
            createProductVisual(item.product_id, "order-mini-svg"),
          ])
        );
      }

      const itemText = (order.items || [])
        .map((item) => `${getStoreProductName(item)} × ${item.quantity}`)
        .join("，");

      const amountChips = [];
      if (Number(order.discount_cents || 0) > 0) {
        amountChips.push(
          el("span", { className: "pill pill-ok", text: `已减 ${formatYuan(order.discount_cents)}` })
        );
      }
      if (Number(order.shipping_cents || 0) === 0) {
        amountChips.push(el("span", { className: "pill pill-neutral", text: "已免运费" }));
      } else {
        amountChips.push(
          el("span", { className: "pill pill-neutral", text: `含运费 ${formatYuan(order.shipping_cents)}` })
        );
      }

      const expanded = Boolean(state.expandedReceiptIds[order.id]);
      const actions = [];

      const detailBtn = el(
        "button",
        { type: "button", className: "btn btn-secondary btn-sm" },
        [createSvgIcon(ICONS.receipt, 13), expanded ? "收起详情" : "订单详情"]
      );
      detailBtn.addEventListener("click", () => {
        state.expandedReceiptIds[order.id] = !expanded;
        renderStorefrontOrders();
      });
      actions.push(detailBtn);

      if (order.status === "pending") {
        const payBtn = el("button", { type: "button", className: "btn btn-primary btn-sm", text: "立即支付" });
        payBtn.addEventListener("click", () => handleOrderAction(order.id, "pay", payBtn, true));
        const cancelBtn = el("button", { type: "button", className: "btn btn-danger btn-sm", text: "取消订单" });
        cancelBtn.addEventListener("click", () => handleOrderAction(order.id, "cancel", cancelBtn, true));
        actions.push(payBtn, cancelBtn);
      } else if (order.status === "paid") {
        const refundBtn = el("button", { type: "button", className: "btn btn-warning btn-sm", text: "申请全额退款" });
        refundBtn.addEventListener("click", () => handleOrderAction(order.id, "refund", refundBtn, true));
        actions.push(refundBtn);
      }

      const buyAgainBtn = el("button", { type: "button", className: "btn btn-secondary btn-sm", text: "再次购买" });
      buyAgainBtn.addEventListener("click", () => handleBuyAgain(order));
      actions.push(buyAgainBtn);

      const card = el("article", { className: "order-card" }, [
        el("div", { className: "order-card-head" }, [
          el("div", { className: "order-card-title" }, [
            el("strong", { className: "mono", text: `订单 #${order.id}` }),
            el("span", { className: "order-card-time mono", text: formatBeijingTime(order.created_at) }),
          ]),
          statusPillStore(order.status),
        ]),
        el("div", { className: "order-card-body" }, [
          thumbStrip,
          el("div", { className: "order-card-items", text: itemText || "订单商品明细" }),
          el("div", { className: "order-card-amount" }, [
            el("span", { className: "prod-price mono", text: formatYuan(order.total_cents) }),
            ...amountChips,
          ]),
        ]),
        buildOrderProgressBar(order.status),
        el("div", { className: "order-card-foot" }, actions),
        expanded ? buildInlineReceipt(order) : null,
      ]);
      listEl.appendChild(card);
    }
  }

  /* ---------- Slide-Over Shopping Bag Drawer ---------- */

  function getCrossSellSuggestions(metrics) {
    if (metrics.totalCount === 0 || metrics.subtotalCents >= DISCOUNT_THRESHOLD_CENTS) {
      return [];
    }
    const gap = DISCOUNT_THRESHOLD_CENTS - metrics.subtotalCents;
    const eligible = state.products.filter((p) => {
      if (p.active === false || p.stock <= 0) return false;
      const qty = Number(state.quantities[p.id] || 0);
      if (qty >= Math.min(99, p.stock)) return false;
      if (gap <= 6000 && Number(p.price_cents || 0) >= DISCOUNT_THRESHOLD_CENTS) return false;
      if (gap >= 1000 && p.id === 6) return false;
      return true;
    });
    const priorityRank = (id) => {
      const idx = CROSS_SELL_PRIORITY.indexOf(id);
      return idx === -1 ? 99 : idx;
    };
    const score = (p) => {
      const price = Number(p.price_cents || 0);
      const notInCart = Number(state.quantities[p.id] || 0) === 0 ? 0 : 1;
      const overshoot = price > gap ? 1 : 0;
      return [notInCart, overshoot, Math.abs(gap - price), priorityRank(p.id)];
    };
    eligible.sort((a, b) => {
      const sa = score(a);
      const sb = score(b);
      for (let i = 0; i < sa.length; i += 1) {
        if (sa[i] !== sb[i]) return sa[i] - sb[i];
      }
      return 0;
    });
    return eligible.slice(0, 2);
  }

  function renderBagDrawer() {
    const metrics = computeCartMetrics();
    const headerCount = $("bag-header-count");
    if (headerCount) {
      headerCount.textContent = `${metrics.totalCount} 件`;
    }

    populatePromoBox($("bag-promo-box"), metrics);

    const listEl = $("bag-items-list");
    clearNode(listEl);

    if (metrics.lines.length === 0) {
      const shopBtn = el("button", { type: "button", className: "btn btn-secondary btn-sm", text: "返回选购" });
      shopBtn.addEventListener("click", closeBagDrawer);
      listEl.appendChild(
        el("div", { className: "bag-empty" }, [
          createSvgIcon(ICONS.bag, 28),
          el("strong", { text: "购物袋还是空的" }),
          el("p", { className: "hint-sm", text: "浏览精选桌面外设与存储配件，实时计算满减与运费。" }),
          shopBtn,
        ])
      );
    } else {
      for (const line of metrics.lines) {
        const p = line.product;
        const meta = getProductMeta(p);
        const maxCap = Math.min(99, Math.max(0, p.stock));

        const minusBtn = el(
          "button",
          {
            type: "button",
            className: "qty-step-btn",
            title: "减少数量",
          },
          [createSvgIcon(ICONS.minus, 12)]
        );
        const plusBtn = el(
          "button",
          {
            type: "button",
            className: "qty-step-btn",
            title: "增加数量",
            disabled: line.qty >= maxCap,
          },
          [createSvgIcon(ICONS.plus, 12)]
        );
        minusBtn.addEventListener("click", () => applyCartQuantity(p.id, line.qty - 1));
        plusBtn.addEventListener("click", () => {
          if (line.qty < maxCap) applyCartQuantity(p.id, line.qty + 1, { pulseBag: true });
        });

        const removeBtn = el(
          "button",
          { type: "button", className: "bag-remove-btn", title: "移除商品" },
          [createSvgIcon(ICONS.trash, 13), "移除"]
        );
        removeBtn.addEventListener("click", () => applyCartQuantity(p.id, 0));

        const row = el("div", { className: "bag-item" }, [
          el("div", { className: "bag-item-thumb" }, [createProductVisual(p.id, "bag-item-svg")]),
          el("div", { className: "bag-item-info" }, [
            el("div", { className: "prod-title", text: getStoreProductName(p) }),
            el("div", { className: "hint-sm mono", text: `${meta.sku} · 单价 ${formatYuan(p.price_cents)}` }),
            el("div", { className: "bag-item-controls" }, [
              el("div", { className: "qty-stepper" }, [
                minusBtn,
                el("span", { className: "qty-val mono", text: String(line.qty) }),
                plusBtn,
              ]),
              el("span", { className: "mono bag-line-total", text: formatYuan(line.lineTotalCents) }),
              removeBtn,
            ]),
          ]),
        ]);
        listEl.appendChild(row);
      }
    }

    // Smart Cross-Sell
    const crossEl = $("bag-cross-sell");
    clearNode(crossEl);
    const suggestions = getCrossSellSuggestions(metrics);
    if (suggestions.length === 0) {
      crossEl.hidden = true;
    } else {
      crossEl.hidden = false;
      const gapText = !metrics.freeShipHit
        ? `再凑 ${formatYuan(FREE_SHIPPING_THRESHOLD_CENTS - metrics.afterDiscount)} 免运费`
        : `再凑 ${formatYuan(DISCOUNT_THRESHOLD_CENTS - metrics.subtotalCents)} 满 ¥200 立减 ¥20`;
      crossEl.appendChild(
        el("div", { className: "cross-sell-head" }, [
          el("strong", { text: "凑单推荐" }),
          el("span", { className: "hint-sm mono", text: gapText }),
        ])
      );
      for (const s of suggestions) {
        const addBtn = el(
          "button",
          { type: "button", className: "btn btn-secondary btn-sm" },
          [createSvgIcon(ICONS.plus, 12), "凑单"]
        );
        addBtn.addEventListener("click", () => {
          const curr = Number(state.quantities[s.id] || 0);
          applyCartQuantity(s.id, curr + 1, { pulseBag: true });
        });
        crossEl.appendChild(
          el("div", { className: "cross-sell-row" }, [
            el("div", { className: "bag-item-thumb" }, [createProductVisual(s.id, "bag-item-svg")]),
            el("div", { className: "cross-sell-meta" }, [
              el("div", { className: "prod-title", text: getStoreProductName(s) }),
              el("div", { className: "hint-sm mono", text: formatYuan(s.price_cents) }),
            ]),
            addBtn,
          ])
        );
      }
    }

    // Footer switching: guest/admin vs customer checkout
    const isCustomer = Boolean(state.token && state.user?.role === "customer");
    $("bag-footer-guest").hidden = isCustomer;
    $("bag-footer-checkout").hidden = !isCustomer;

    const guestBtn = $("bag-guest-login-btn");
    if (guestBtn) {
      guestBtn.textContent =
        state.user?.role === "admin"
          ? "切换至买家账号 student_a 并结算"
          : "一键登录 student_a 并结算";
    }

    const summaryBox = $("bag-summary-box");
    clearNode(summaryBox);
    if (isCustomer) {
      const verified =
        state.bagQuote && state.bagQuoteKey === buildCartSignature() ? state.bagQuote : null;
      const subtotal = verified ? verified.subtotal_cents : metrics.subtotalCents;
      const discount = verified ? verified.discount_cents : metrics.discountCents;
      const shipping = verified ? verified.shipping_cents : metrics.shippingCents;
      const total = verified ? verified.total_cents : metrics.estimatedTotalCents;

      if (verified) {
        summaryBox.appendChild(
          el("div", { className: "bag-verified-badge" }, [
            createSvgIcon(ICONS.checkCircle, 13),
            "服务端已核验",
          ])
        );
      }

      summaryBox.append(
        el("div", { className: "bag-summary-rows mono" }, [
          el("span", { text: "商品小计" }),
          el("span", { text: formatYuan(subtotal) }),
        ]),
        el("div", { className: "bag-summary-rows mono" }, [
          el("span", { text: "满减优惠" }),
          el("span", {
            className: discount > 0 ? "summary-discount" : "",
            text: discount > 0 ? `- ${formatYuan(discount)}` : "¥0.00",
          }),
        ]),
        el("div", { className: "bag-summary-rows mono" }, [
          el("span", { text: "运费" }),
          el("span", { text: subtotal > 0 && shipping === 0 ? "免运费" : formatYuan(shipping) }),
        ]),
        el("div", { className: "bag-summary-rows mono summary-grand" }, [
          el("span", { text: verified ? "实付总额" : "预计应付" }),
          el("span", { text: formatYuan(total) }),
        ])
      );
    }

    const hasItems = metrics.lines.length > 0;
    $("bag-quote-btn").disabled = !hasItems;
    $("bag-checkout-btn").disabled = !hasItems;
  }

  async function handleBagQuote() {
    const items = selectedItems();
    if (items.length === 0) {
      showBanner("warn", "购物袋为空，请先加入商品。");
      return;
    }
    const res = await apiFetch("POST", "/api/v1/orders/quote", {
      body: { items },
      button: $("bag-quote-btn"),
    });
    if (res.ok && res.data) {
      state.bagQuote = res.data;
      state.bagQuoteKey = buildCartSignature();
      renderBagDrawer();
      renderSummaryBox("试算报价结果（只读，未占用库存）", res.data, `request_id=${res.requestId}`);
      showBanner("ok", `报价已核验：实付 ${formatYuan(res.data.total_cents)}`, { autoHideMs: 3800 });
    } else {
      showBanner("error", formatStoreErrorMessage(res));
      await loadProducts();
    }
  }

  async function handleBagCheckout() {
    const items = selectedItems();
    if (items.length === 0) {
      showBanner("warn", "购物袋为空，请先加入商品。");
      return;
    }
    const key = generateKey("bag");
    const res = await apiFetch("POST", "/api/v1/orders", {
      headers: { "Idempotency-Key": key },
      body: { items },
      button: $("bag-checkout-btn"),
    });
    if (res.ok && res.data) {
      state.quantities = {};
      state.bagQuote = null;
      state.bagQuoteKey = "";
      state.ordersPage = 1;
      closeBagDrawer();
      syncCartUI();
      setLifecycle(res.data.status || "pending", `订单 #${res.data.id} · 商城结算创建成功`);
      await Promise.all([loadProducts(), loadCustomerOrders()]);
      showBanner(
        "ok",
        `下单成功！订单 #${res.data.id} 已创建（应付 ${formatYuan(res.data.total_cents)}），可在下方“我的订单”继续支付。`
      );
      const ordersSection = $("store-orders-section");
      if (ordersSection && state.view === "storefront") {
        ordersSection.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    } else {
      showBanner("error", formatStoreErrorMessage(res));
      await loadProducts();
    }
  }

  /* ---------- View 2: QA Catalog, Summary Box, Orders & Admin ---------- */

  function renderProducts() {
    const tbody = $("products-tbody");
    if (!tbody) return;
    clearNode(tbody);
    const allowEdge = $("allow-edge-qty").checked;
    const isAdmin = Boolean(state.user && state.user.role === "admin");

    if (state.products.length === 0) {
      const tr = el("tr", null, [el("td", { attrs: { colspan: "6" }, text: "暂无在售商品。" })]);
      tbody.appendChild(tr);
      renderCartAndPromo();
      return;
    }

    for (const p of state.products) {
      const qtyVal = Number(state.quantities[p.id] ?? 0);
      const isDisabled = isAdmin || (!allowEdge && p.stock <= 0);
      const maxAllowed = allowEdge ? 99 : Math.min(99, Math.max(0, p.stock));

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
        disabled: isDisabled,
      });

      const minusBtn = el(
        "button",
        {
          type: "button",
          className: "qty-step-btn",
          title: "减少数量",
          disabled: isDisabled,
        },
        [createSvgIcon(ICONS.minus, 13)]
      );
      const plusBtn = el(
        "button",
        {
          type: "button",
          className: "qty-step-btn",
          title: "增加数量",
          disabled: isDisabled,
        },
        [createSvgIcon(ICONS.plus, 13)]
      );

      function applyQty(nextVal) {
        const clamped = Math.max(0, Math.min(99, Math.trunc(Number(nextVal) || 0)));
        input.value = String(clamped);
        applyCartQuantity(p.id, clamped, { skipQaTable: true });
      }

      input.addEventListener("input", () => {
        const parsed = Number(input.value);
        const val = !input.value || Number.isNaN(parsed) || parsed <= 0 ? 0 : Math.min(99, Math.trunc(parsed));
        applyCartQuantity(p.id, val, { skipQaTable: true });
      });

      minusBtn.addEventListener("click", () => applyQty((state.quantities[p.id] || 0) - 1));
      plusBtn.addEventListener("click", () => {
        const curr = Number(state.quantities[p.id] || 0);
        const cap = allowEdge ? 99 : Math.max(curr, maxAllowed);
        applyQty(Math.min(cap, curr + 1));
      });

      const stepper = el("div", { className: `qty-stepper${isDisabled ? " is-disabled" : ""}` }, [
        minusBtn,
        input,
        plusBtn,
      ]);

      const row = el("tr", null, [
        el("td", null, [el("span", { className: "sku-id mono", text: `#${p.id}` })]),
        el("td", { className: "product-name", text: p.name }),
        el("td", { className: "mono", text: formatCents(p.price_cents) }),
        el("td", null, [stockPillQa(p.stock)]),
        el("td", null, [
          el("span", {
            className: p.active ? "pill pill-ok" : "pill pill-cancelled",
            text: p.active ? "在售" : "已下架",
          }),
        ]),
        el("td", null, [stepper]),
      ]);
      tbody.appendChild(row);
    }
    renderCartAndPromo();
  }

  function renderSummaryBox(title, data, noteText) {
    const box = $("quote-result-box");
    if (!box) return;
    clearNode(box);
    box.appendChild(el("strong", { text: title }));
    if (noteText) {
      box.appendChild(el("p", { className: "hint-sm mono", text: noteText }));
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
      el("span", {
        className: data.discount_cents > 0 ? "summary-discount" : "",
        text: `- ${formatCents(data.discount_cents)}`,
      }),
      el("span", { text: "运费" }),
      el("span", { text: formatCents(data.shipping_cents) }),
      el("span", { className: "summary-grand", text: "应付总额" }),
      el("span", { className: "summary-grand", text: formatCents(data.total_cents) }),
    ]);
    box.appendChild(totals);

    const subtotal = Number(data.subtotal_cents || 0);
    const pct = Math.min(100, Math.round((subtotal / DISCOUNT_THRESHOLD_CENTS) * 100));
    const miniText =
      subtotal >= DISCOUNT_THRESHOLD_CENTS
        ? "服务端核验：满 ¥200 减 ¥20 与免运费已生效"
        : Number(data.shipping_cents || 0) === 0
          ? `服务端核验：已免 ¥10 运费，距满 ¥200 减 ¥20 差 ${formatYuan(DISCOUNT_THRESHOLD_CENTS - subtotal)}`
          : `服务端核验：满 ¥99 免 ¥10 运费进度 ${pct}%`;
    const miniFill = el("div", { className: "summary-promo-mini-fill" });
    miniFill.style.width = `${pct}%`;
    box.appendChild(
      el("div", { className: "summary-promo-mini" }, [
        el("div", { text: miniText }),
        el("div", { className: "summary-promo-mini-bar" }, [miniFill]),
      ])
    );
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
    state.ordersTotal = data.total || 0;
    state.customerOrders = data.items || [];

    const tbody = $("customer-orders-tbody");
    clearNode(tbody);
    const maxPage = Math.max(1, Math.ceil(state.ordersTotal / state.ordersPageSize));
    $("orders-page-info").textContent = `第 ${state.ordersPage} / ${maxPage} 页（共 ${state.ordersTotal} 单）`;
    $("orders-prev-btn").disabled = state.ordersPage <= 1;
    $("orders-next-btn").disabled = state.ordersPage >= maxPage;

    if (state.customerOrders.length === 0) {
      tbody.appendChild(el("tr", null, [el("td", { attrs: { colspan: "6" }, text: "暂无订单。" })]));
    } else {
      for (const order of state.customerOrders) {
        const actionBox = el("div", { className: "form-actions" });

        const detailBtn = el("button", { type: "button", className: "btn btn-secondary btn-sm", text: "详情" });
        detailBtn.addEventListener("click", () => loadOrderDetail(order.id, detailBtn));
        actionBox.appendChild(detailBtn);

        if (order.status === "pending") {
          const payBtn = el("button", { type: "button", className: "btn btn-primary btn-sm", text: "模拟支付" });
          payBtn.addEventListener("click", () => handleOrderAction(order.id, "pay", payBtn, false));
          const cancelBtn = el("button", { type: "button", className: "btn btn-danger btn-sm", text: "取消订单" });
          cancelBtn.addEventListener("click", () => handleOrderAction(order.id, "cancel", cancelBtn, false));
          actionBox.appendChild(payBtn);
          actionBox.appendChild(cancelBtn);
        } else if (order.status === "paid") {
          const refundBtn = el("button", { type: "button", className: "btn btn-warning btn-sm", text: "全额退款" });
          refundBtn.addEventListener("click", () => handleOrderAction(order.id, "refund", refundBtn, false));
          actionBox.appendChild(refundBtn);
        }

        tbody.appendChild(
          el("tr", null, [
            el("td", null, [el("span", { className: "sku-id mono", text: `#${order.id}` })]),
            el("td", null, [statusPillQa(order.status)]),
            el("td", { className: "mono", text: formatBeijingTime(order.created_at) }),
            el("td", { text: renderItemSummaryText(order.items) }),
            el("td", { className: "mono", text: renderAmountSummaryText(order) }),
            el("td", null, [actionBox]),
          ])
        );
      }
    }

    renderStorefrontOrders();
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
    setLifecycle(order.status, `正在查看订单 #${order.id} · 当前状态 ${order.status}`);
  }

  function renderAdminProducts(items) {
    const tbody = $("admin-products-tbody");
    clearNode(tbody);
    for (const p of items || []) {
      tbody.appendChild(
        el("tr", null, [
          el("td", null, [el("span", { className: "sku-id mono", text: `#${p.id}` })]),
          el("td", { className: "product-name", text: p.name }),
          el("td", { className: "mono", text: formatCents(p.price_cents) }),
          el("td", null, [stockPillQa(p.stock)]),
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
          el("td", null, [el("span", { className: "sku-id mono", text: `#${order.id}` })]),
          el("td", { className: "mono", text: ({ 1: "student_a (#1)", 2: "student_b (#2)", 3: "admin (#3)" })[order.user_id] || ("user_" + order.user_id) }),
          el("td", null, [statusPillQa(order.status)]),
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
    const anomalies = rec.anomalies || [];

    const shield = el("div", { className: `reconcile-shield${rec.consistent ? "" : " is-anomaly"}` }, [
      el("div", { className: "shield-main" }, [
        el("div", { className: "shield-icon" }, [
          createSvgIcon(rec.consistent ? ICONS.shield : ICONS.alertTriangle, 20),
        ]),
        el("div", null, [
          el("div", {
            className: "shield-title",
            text: rec.consistent
              ? "账目 100% 守恒 (consistent)"
              : `发现 ${anomalies.length} 条对账异常 (inconsistent)`,
          }),
          el("div", {
            className: "shield-sub",
            text: rec.consistent
              ? `支付 ${flows.payments?.count ?? 0} 笔与退款 ${flows.refunds?.count ?? 0} 笔独立核算后完全匹配订单状态，零孤儿流水、零金额偏差。`
              : "只读审计不自动修复异常数据，请结合下方异常明细与 X-Request-ID 排查日志。",
          }),
        ]),
      ]),
      el("span", {
        className: `pill mono ${rec.consistent ? "pill-ok" : "pill-error"}`,
        text: formatBeijingTime(rec.generated_at),
      }),
    ]);
    summary.appendChild(shield);

    const cards = [
      { label: "订单总数", value: String(rec.orders?.total ?? 0), sub: "全平台历史快照", tone: "" },
      { label: "pending / paid", value: `${byStatus.pending ?? 0} / ${byStatus.paid ?? 0}`, sub: "待支付 / 已支付", tone: "kpi-amber" },
      { label: "cancelled / refunded", value: `${byStatus.cancelled ?? 0} / ${byStatus.refunded ?? 0}`, sub: "已取消 / 已全额退款", tone: "kpi-indigo" },
      { label: "净支付金额", value: formatYuan(flows.net_paid_cents ?? 0), sub: `${flows.net_paid_cents ?? 0} 分 (支付 − 退款)`, tone: rec.consistent ? "kpi-emerald" : "kpi-rose" },
      { label: "支付流水累计", value: formatYuan(flows.payments?.total_cents ?? 0), sub: `共 ${flows.payments?.count ?? 0} 笔成功模拟支付`, tone: "" },
      { label: "退款流水累计", value: formatYuan(flows.refunds?.total_cents ?? 0), sub: `共 ${flows.refunds?.count ?? 0} 笔全额退款`, tone: "kpi-indigo" },
      { label: "对账结论", value: rec.consistent ? "PASS" : "ALERT", sub: rec.consistent ? "consistent = true" : `anomalies = ${anomalies.length}`, tone: rec.consistent ? "kpi-emerald" : "kpi-rose" },
      { label: "核算币种", value: rec.currency || "CNY", sub: "整数分精确求和", tone: "" },
    ];
    for (const card of cards) {
      summary.appendChild(
        el("div", { className: `kpi-card ${card.tone}`.trim() }, [
          el("div", { className: "kpi-label", text: card.label }),
          el("div", { className: "kpi-value", text: card.value }),
          el("div", { className: "kpi-sub mono", text: card.sub }),
        ])
      );
    }

    const wrap = $("reconcile-anomalies-wrap");
    const tbody = $("reconcile-anomalies-tbody");
    clearNode(tbody);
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

  /* ---------- View 2: Playbooks & Batch Runner ---------- */

  function renderPlaybooksSummary() {
    const badge = $("playbooks-summary-badge");
    if (!badge) return;
    let passed = 0;
    let failed = 0;
    for (const pb of PLAYBOOKS) {
      const r = state.playbookResults[pb.id];
      if (!r) continue;
      if (r.pass) passed += 1;
      else failed += 1;
    }
    if (failed > 0) {
      badge.className = "pill pill-error mono";
      badge.textContent = `${passed} / 5 PASS · ${failed} FAIL`;
    } else if (passed === PLAYBOOKS.length) {
      badge.className = "pill pill-ok mono";
      badge.textContent = "5 / 5 PASS";
    } else if (passed > 0) {
      badge.className = "pill pill-sapphire mono";
      badge.textContent = `${passed} / 5 PASS`;
    } else {
      badge.className = "pill pill-neutral mono";
      badge.textContent = "0 / 5 PASS";
    }
  }

  function renderPlaybooks() {
    const grid = $("playbook-grid");
    if (!grid) return;
    clearNode(grid);

    const anyRunning = state.playbookRunningId !== null || state.batchRunning;

    for (const pb of PLAYBOOKS) {
      const result = state.playbookResults[pb.id];
      const isRunning = state.playbookRunningId === pb.id;
      let cardStateClass = "";
      let verdictClass = "verdict-idle";
      let verdictText = "点击演练";
      let verdictIcon = ICONS.play;
      let note = "";

      if (isRunning) {
        cardStateClass = "is-running";
        verdictClass = "verdict-running";
        verdictText = "演练中...";
        verdictIcon = ICONS.refresh;
        note = "正在调用真实接口执行断言";
      } else if (result) {
        cardStateClass = result.pass ? "is-pass" : "is-fail";
        verdictClass = result.pass ? "verdict-pass" : "verdict-fail";
        verdictText = result.badge;
        verdictIcon = result.pass ? ICONS.check : ICONS.alertTriangle;
        note = result.note;
      }

      const card = el(
        "button",
        {
          type: "button",
          className: `playbook-card ${cardStateClass}`.trim(),
          disabled: anyRunning,
          attrs: { "data-testid": `playbook-${pb.id}` },
        },
        [
          el("div", null, [
            el("div", { className: "playbook-top" }, [
              el("span", { className: "playbook-code", text: pb.code }),
              el("span", { className: `playbook-expect ${pb.expectTone}`, text: pb.expectLabel }),
            ]),
            el("div", { className: "playbook-title", text: pb.title }),
            el("div", { className: "playbook-desc", text: pb.desc }),
          ]),
          el("div", { className: "playbook-footer" }, [
            el("span", { className: `verdict-badge ${verdictClass}` }, [
              createSvgIcon(verdictIcon, 11),
              verdictText,
            ]),
            note ? el("span", { className: "playbook-note mono", text: note }) : null,
          ]),
        ]
      );
      card.addEventListener("click", () => runPlaybook(pb.id));
      grid.appendChild(card);
    }

    renderPlaybooksSummary();
  }

  /* ---------- View 2: R01-R10 QA Coverage Dossier ---------- */

  function renderDossier() {
    const tbody = $("qa-dossier-tbody");
    const filtersBar = $("qa-dossier-filters");
    if (!tbody) return;

    if (filtersBar) {
      for (const chip of filtersBar.querySelectorAll("button")) {
        const f = chip.getAttribute("data-filter") || "";
        chip.classList.toggle("is-active", f === state.dossierFilter);
      }
    }

    clearNode(tbody);
    const activeFilter = state.dossierFilter;
    const rows = QA_DOSSIER.filter((item) => {
      if (activeFilter === "all") return true;
      if (activeFilter === "p0") return item.prio === "P0";
      return item.domain === activeFilter;
    });

    for (const item of rows) {
      let pbCell;
      if (item.playbookId) {
        const runBtn = el(
          "button",
          {
            type: "button",
            className: "btn btn-secondary btn-sm",
            title: item.playbookNote || undefined,
          },
          [
            createSvgIcon(ICONS.play, 11),
            `${item.playbookCode} 演练`,
          ]
        );
        runBtn.addEventListener("click", () => {
          const grid = $("playbook-grid");
          if (grid) grid.scrollIntoView({ behavior: "smooth", block: "center" });
          runPlaybook(item.playbookId);
        });
        pbCell = el(
          "td",
          null,
          item.playbookNote
            ? [runBtn, el("div", { className: "mono hint-sm", text: item.playbookNote })]
            : [runBtn]
        );
      } else {
        pbCell = el("td", { className: "mono hint-sm", text: item.playbookCode || "—" });
      }

      tbody.appendChild(
        el("tr", null, [
          el("td", null, [
            el("span", {
              className: `pill mono ${item.prio === "P0" ? "prio-p0" : "prio-p1"}`,
              text: `${item.id} · ${item.prio}`,
            }),
          ]),
          el("td", { className: "product-name", text: item.title }),
          el("td", null, [el("span", { className: "pill pill-neutral", text: item.domainLabel })]),
          el("td", { className: "mono", text: item.cases }),
          el("td", { className: "mono", text: item.pytestFile }),
          el("td", { className: "mono", text: item.postman }),
          pbCell,
        ])
      );
    }
  }

  /* ---------- Auth & Workspace Sync ---------- */

  function renderPb5Receipt() {
    const elBox = $("pb5-audit-receipt");
    if (!elBox) return;
    clearNode(elBox);
    if (!state.pb5Receipt) {
      elBox.hidden = true;
      return;
    }
    const { consistent, netPaidCents } = state.pb5Receipt;
    elBox.hidden = false;
    elBox.className = `pb5-audit-receipt ${consistent ? "is-ok" : "is-fail"}`;
    elBox.appendChild(createSvgIcon(consistent ? ICONS.shield : ICONS.alertTriangle, 14));
    elBox.appendChild(
      el("span", {
        className: "mono",
        text: `PB-05 管理员对账核验：consistent=${consistent} · 净支付 ${formatYuan(netPaidCents)}（已保留 student_a 买家会话，临时审计 Token 已自动吊销）`,
      })
    );
  }

  function renderAdminSwitchHint() {
    const hint = $("admin-switch-hint");
    if (!hint) return;
    hint.hidden = Boolean(state.user && state.user.role === "admin");
    renderPb5Receipt();
  }

  function renderSessionBadge() {
    const badge = $("session-badge");
    if (!badge) return;
    const loggedIn = Boolean(state.token && state.user);
    const role = state.user?.role || null;
    const isStore = state.view === "storefront";
    if (!loggedIn) {
      badge.className = "pill pill-neutral";
      badge.textContent = isStore ? "未登录" : "未登录（匿名）";
    } else if (role === "customer") {
      badge.className = "pill pill-ok";
      badge.textContent = isStore
        ? `${state.user.username} · 买家`
        : `已登录：${state.user.username} (customer)`;
    } else {
      badge.className = "pill pill-paid";
      badge.textContent = isStore
        ? `${state.user.username} · 管理员`
        : `已登录：${state.user.username} (admin)`;
    }
  }

  function syncAuthUI() {
    const loggedIn = Boolean(state.token && state.user);
    const role = state.user?.role || null;
    $("logout-btn").hidden = !loggedIn;
    $("me-btn").hidden = !loggedIn;

    const heroBtn = $("hero-auth-btn");
    if (heroBtn) {
      const labelSpan = heroBtn.querySelector("span");
      const labelText = loggedIn ? `当前：${state.user.username}（切换）` : "快速切换演示买家";
      if (labelSpan) {
        labelSpan.textContent = labelText;
      } else {
        heroBtn.textContent = labelText;
      }
    }

    renderSessionBadge();

    if (!loggedIn) {
      $("customer-workspace").hidden = false;
      $("customer-orders-card").hidden = true;
      $("admin-workspace").hidden = true;
    } else if (role === "customer") {
      $("customer-workspace").hidden = false;
      $("customer-orders-card").hidden = false;
      $("admin-workspace").hidden = true;
    } else {
      $("customer-workspace").hidden = true;
      $("customer-orders-card").hidden = true;
      $("admin-workspace").hidden = false;
    }

    renderAdminSwitchHint();
    renderAccountCurrentInfo();
    syncCartUI();
    renderStorefrontOrders();
  }

  /* ---------- API Actions ---------- */

  async function checkHealth() {
    const badge = $("health-badge");
    const res = await apiFetch("GET", "/health", { suppressAuthReset: true });
    if (res.ok && res.data?.status === "ok") {
      badge.className = "pill pill-ok topbar-dev-only";
      badge.textContent = `服务正常 v${res.data.version}`;
    } else {
      badge.className = "pill pill-error topbar-dev-only";
      badge.textContent = "服务异常";
    }
  }

  async function loadProducts(button = null) {
    const res = await apiFetch("GET", "/api/v1/products", { button });
    if (res.ok && res.data) {
      state.products = res.data.items || [];
      syncCartUI();
    } else if (!res.ok) {
      showBanner("error", formatErrorMessage(res));
    }
    return res;
  }

  async function loadCustomerOrders(button = null) {
    if (!state.token || state.user?.role !== "customer") return null;
    const path = `/api/v1/orders?page=${state.ordersPage}&page_size=${state.ordersPageSize}`;
    const res = await apiFetch("GET", path, { button });
    if (res.ok && res.data) {
      renderCustomerOrders(res.data);
    } else if (!res.ok) {
      showBanner("error", formatErrorMessage(res));
    }
    return res;
  }

  async function loadOrderDetail(orderId, button = null) {
    const res = await apiFetch("GET", `/api/v1/orders/${orderId}`, { button });
    if (res.ok && res.data) {
      renderOrderDetail(res.data);
    } else {
      showBanner("error", formatErrorMessage(res));
    }
  }

  async function handleOrderAction(orderId, action, button, friendlyMode = false) {
    const res = await apiFetch("POST", `/api/v1/orders/${orderId}/${action}`, { button });
    if (res.ok && res.data) {
      const labelMap = {
        pay: friendlyMode ? "支付成功" : "模拟支付成功",
        cancel: friendlyMode ? "订单已取消" : "订单已取消并释放库存",
        refund: friendlyMode ? "全额退款已完成" : "全额退款成功并返还库存",
      };
      const statusMap = { pay: "paid", cancel: "cancelled", refund: "refunded" };
      setLifecycle(statusMap[action], `订单 #${orderId} · ${labelMap[action]}`);
      showBanner(
        "ok",
        friendlyMode
          ? `订单 #${orderId} ${labelMap[action]}。`
          : `订单 #${orderId} ${labelMap[action]} [request_id=${res.requestId}]`
      );
      await Promise.all([loadProducts(), loadCustomerOrders()]);
      if (!$("order-detail-panel").hidden && !friendlyMode) {
        await loadOrderDetail(orderId);
      }
    } else {
      showBanner("error", friendlyMode ? formatStoreErrorMessage(res) : formatErrorMessage(res));
    }
  }

  async function loadAdminData(button = null) {
    if (!state.token || state.user?.role !== "admin") return null;
    const [prodRes, ordRes, recRes] = await Promise.all([
      apiFetch("GET", "/api/v1/admin/products"),
      apiFetch("GET", `/api/v1/admin/orders?page=${state.adminOrdersPage}&page_size=${state.adminOrdersPageSize}`),
      apiFetch("GET", "/api/v1/admin/reconciliation", { button }),
    ]);
    if (prodRes.ok && prodRes.data) renderAdminProducts(prodRes.data.items || []);
    if (ordRes.ok && ordRes.data) renderAdminOrders(ordRes.data);
    if (recRes.ok && recRes.data) renderReconciliation(recRes.data);
    return { prodRes, ordRes, recRes };
  }

  async function applyAuthLoginResult(res, usernameForInput, options = {}) {
    const { silentBanner = false, skipRoleDataLoad = false } = options;
    if (res.ok && res.data) {
      state.token = res.data.access_token;
      state.user = res.data.user;
      $("username-input").value = usernameForInput || res.data.user?.username || "";
      $("password-input").value = "";
      state.ordersPage = 1;
      state.adminOrdersPage = 1;
      state.customerOrders = [];
      state.expandedReceiptIds = {};
      state.bagQuote = null;
      state.bagQuoteKey = "";
      $("order-detail-panel").hidden = true;
      if (state.accountModalOpen) {
        closeAccountModal();
      }
      syncAuthUI();
      if (!silentBanner) {
        showBanner(
          "ok",
          state.view === "storefront"
            ? `已登录：${state.user.username}`
            : `登录成功：${state.user.username}（角色 ${state.user.role}）[request_id=${res.requestId}]`,
          { autoHideMs: 3800 }
        );
      }
      if (!skipRoleDataLoad) {
        if (state.user.role === "customer") {
          await Promise.all([loadProducts(), loadCustomerOrders()]);
        } else {
          await loadAdminData();
        }
      }
    } else {
      showBanner("error", state.view === "storefront" ? formatStoreErrorMessage(res) : formatErrorMessage(res));
    }
    return res;
  }

  async function loginWithCredentials(username, password, button = null, options = {}) {
    const res = await apiFetch("POST", "/api/v1/auth/login", {
      body: { username, password },
      button,
      suppressAuthReset: true,
      omitAuth: true,
    });
    return applyAuthLoginResult(res, username, options);
  }

  async function loginWithDemoAccount(accountKey, button = null, options = {}) {
    const res = await apiFetch("POST", "/api/v1/auth/demo-login", {
      body: { account: accountKey },
      button,
      suppressAuthReset: true,
      omitAuth: true,
    });
    return applyAuthLoginResult(res, accountKey, options);
  }

  async function handleLogin(event) {
    event.preventDefault();
    const username = $("username-input").value;
    const password = $("password-input").value;
    await loginWithCredentials(username, password, $("login-btn"));
  }

  async function handleLogout() {
    const btn = $("logout-btn");
    const res = await apiFetch("POST", "/api/v1/auth/logout", { button: btn });
    state.token = null;
    state.user = null;
    state.customerOrders = [];
    state.expandedReceiptIds = {};
    state.bagQuote = null;
    state.bagQuoteKey = "";
    $("order-detail-panel").hidden = true;
    syncAuthUI();
    if (res.ok) {
      showBanner(
        "ok",
        state.view === "storefront"
          ? "已安全退出登录。"
          : `已退出登录，当前会话 Token 已在服务端撤销 [request_id=${res.requestId}]`,
        { autoHideMs: 3800 }
      );
    } else {
      showBanner("warn", state.view === "storefront" ? formatStoreErrorMessage(res) : formatErrorMessage(res));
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
      setLifecycle(
        res.data.status || "pending",
        isReplay
          ? `订单 #${res.data.id} · 幂等重放 200（库存未重复扣减）`
          : `订单 #${res.data.id} · 新建成功 201（已占用库存）`
      );
      showBanner(isReplay ? "warn" : "ok", title);
      if (!$("keep-key-checkbox").checked) {
        keyInput.value = generateKey();
      }
      await Promise.all([loadProducts(), loadCustomerOrders()]);
    } else {
      showBanner("error", formatErrorMessage(res));
    }
  }

  /* ---------- Playbook Engine ---------- */

  function pickInStockProducts() {
    const available = state.products.filter((p) => p.active && p.stock >= 1);
    const primary = available.find((p) => p.id === 1) || available[0] || null;
    const secondary = available.find((p) => primary && p.id !== primary.id) || null;
    return { primary, secondary };
  }

  function pickOutOfStockTarget() {
    const zero = state.products.find((p) => p.id === 4 && p.stock === 0) || state.products.find((p) => p.stock <= 0);
    if (zero) return { product: zero, quantity: 1 };
    const lowest = [...state.products].sort((a, b) => a.stock - b.stock)[0];
    if (lowest && lowest.stock < 99) return { product: lowest, quantity: lowest.stock + 1 };
    return null;
  }

  async function ensureStudentASession() {
    if (state.token && state.user?.username === "student_a") {
      return { ok: true };
    }
    return loginWithDemoAccount("student_a", null, {
      silentBanner: true,
    });
  }

  async function runPlaybook(playbookId) {
    if (state.playbookRunningId) return;
    state.playbookRunningId = playbookId;
    renderPlaybooks();

    try {
      const authRes = await ensureStudentASession();
      if (!authRes.ok) {
        state.playbookResults[playbookId] = { pass: false, badge: "FAIL · 登录", note: "student_a 登录失败" };
        return;
      }
      await loadProducts();

      if (playbookId === "pb1") {
        const { primary } = pickInStockProducts();
        if (!primary) {
          state.playbookResults.pb1 = { pass: false, badge: "FAIL · 库存", note: "无可用有库存商品" };
          showBanner("warn", "剧本1 中止：当前无有库存商品可下单。");
          return;
        }
        const stockBefore = primary.stock;
        const key = generateKey("pb1");
        $("idempotency-key-input").value = key;
        const body = { items: [{ product_id: primary.id, quantity: 1 }] };

        const r1 = await apiFetch("POST", "/api/v1/orders", { headers: { "Idempotency-Key": key }, body });
        const afterFirst = await loadProducts();
        const stockAfter1 = (afterFirst.data?.items || []).find((p) => p.id === primary.id)?.stock;

        const r2 = await apiFetch("POST", "/api/v1/orders", { headers: { "Idempotency-Key": key }, body });
        const afterSecond = await loadProducts();
        const stockAfter2 = (afterSecond.data?.items || []).find((p) => p.id === primary.id)?.stock;
        await loadCustomerOrders();

        const pass =
          r1.status === 201 &&
          r2.status === 200 &&
          r1.data?.id === r2.data?.id &&
          stockAfter1 === stockBefore - 1 &&
          stockAfter2 === stockAfter1;

        if (r2.data) {
          renderSummaryBox(`剧本1：订单 #${r2.data.id}（${r1.status}→${r2.status} 幂等重放）`, r2.data, `Key=${key}`);
          setLifecycle(
            r2.data.status || "pending",
            `剧本1 · 订单 #${r2.data.id} 幂等重放命中，库存 ${stockBefore}→${stockAfter1}→${stockAfter2}`
          );
        }
        state.playbookResults.pb1 = {
          pass,
          badge: pass ? "PASS · 201→200" : `FAIL · ${r1.status}→${r2.status}`,
          note: `库存 ${stockBefore}→${stockAfter1}→${stockAfter2} · 同单 #${r1.data?.id ?? "-"}`,
        };
        showBanner(
          pass ? "ok" : "error",
          `剧本1 演练${pass ? "通过" : "未通过"}：HTTP ${r1.status}→${r2.status}，库存 ${stockBefore}→${stockAfter1}→${stockAfter2}`
        );
      } else if (playbookId === "pb2") {
        const { primary, secondary } = pickInStockProducts();
        if (!primary) {
          state.playbookResults.pb2 = { pass: false, badge: "FAIL · 库存", note: "无可用商品" };
          return;
        }
        const key = generateKey("pb2");
        $("idempotency-key-input").value = key;
        const firstBody = { items: [{ product_id: primary.id, quantity: 1 }] };
        const conflictBody = secondary
          ? { items: [{ product_id: secondary.id, quantity: 1 }] }
          : { items: [{ product_id: primary.id, quantity: 2 }] };

        const r1 = await apiFetch("POST", "/api/v1/orders", { headers: { "Idempotency-Key": key }, body: firstBody });
        const r2 = await apiFetch("POST", "/api/v1/orders", { headers: { "Idempotency-Key": key }, body: conflictBody });
        await Promise.all([loadProducts(), loadCustomerOrders()]);

        const pass = r1.status === 201 && r2.status === 409;
        if (r1.data) {
          renderSummaryBox(`剧本2：订单 #${r1.data.id} 已占 Key，改清单被 ${r2.status} 拦截`, r1.data, `Key=${key}`);
          setLifecycle(r1.data.status || "pending", `剧本2 · 同 Key 改清单触发 HTTP ${r2.status} 冲突拦截`);
        }
        state.playbookResults.pb2 = {
          pass,
          badge: pass ? "PASS · 409 拦截" : `FAIL · ${r1.status}→${r2.status}`,
          note: `首单 #${r1.data?.id ?? "-"} (${r1.status}) · 改清单 → ${r2.status}`,
        };
        showBanner(
          pass ? "ok" : "error",
          `剧本2 演练${pass ? "通过" : "未通过"}：首单 ${r1.status}，同 Key 改清单返回 ${r2.status}`
        );
      } else if (playbookId === "pb3") {
        const target = pickOutOfStockTarget();
        if (!target) {
          state.playbookResults.pb3 = { pass: false, badge: "FAIL · 条件", note: "未找到可触发超库存的商品" };
          return;
        }
        const key = generateKey("pb3");
        $("idempotency-key-input").value = key;
        const r = await apiFetch("POST", "/api/v1/orders", {
          headers: { "Idempotency-Key": key },
          body: { items: [{ product_id: target.product.id, quantity: target.quantity }] },
        });
        await Promise.all([loadProducts(), loadCustomerOrders()]);

        const pass = r.status === 409;
        state.playbookResults.pb3 = {
          pass,
          badge: pass ? "PASS · 409 拦截" : `FAIL · ${r.status}`,
          note: `#${target.product.id} ${target.product.name} (库存 ${target.product.stock}) × ${target.quantity} → ${r.status}`,
        };
        showBanner(
          pass ? "ok" : "error",
          `剧本3 演练${pass ? "通过" : "未通过"}：超库存请求返回 HTTP ${r.status} [request_id=${r.requestId}]`
        );
      } else if (playbookId === "pb4") {
        const r = await apiFetch("GET", "/api/v1/admin/reconciliation");
        const pass = r.status === 403 && r.data?.code === "HTTP_403";
        state.playbookResults.pb4 = {
          pass,
          badge: pass ? "PASS · 403 拦截" : `FAIL · ${r.status}`,
          note: `student_a → /admin/reconciliation → ${r.status} ${r.data?.code || ""}`,
        };
        showBanner(
          pass ? "ok" : "error",
          `剧本4 演练${pass ? "通过" : "未通过"}：普通用户越权对账返回 HTTP ${r.status} [request_id=${r.requestId}]`
        );
      } else if (playbookId === "pb5") {
        const { primary } = pickInStockProducts();
        if (!primary) {
          state.playbookResults.pb5 = { pass: false, badge: "FAIL · 库存", note: "无可用有库存商品" };
          return;
        }
        const key = generateKey("pb5");
        const createRes = await apiFetch("POST", "/api/v1/orders", {
          headers: { "Idempotency-Key": key },
          body: { items: [{ product_id: primary.id, quantity: 1 }] },
        });
        if (createRes.status !== 201 || !createRes.data) {
          state.playbookResults.pb5 = {
            pass: false,
            badge: `FAIL · 下单 ${createRes.status}`,
            note: formatErrorMessage(createRes),
          };
          showBanner("error", `剧本5 下单失败：${formatErrorMessage(createRes)}`);
          return;
        }
        const orderId = createRes.data.id;
        setLifecycle("pending", `剧本5 · 订单 #${orderId} 创建成功 (201)`);

        const payRes = await apiFetch("POST", `/api/v1/orders/${orderId}/pay`);
        if (payRes.status !== 200) {
          state.playbookResults.pb5 = {
            pass: false,
            badge: `FAIL · 支付 ${payRes.status}`,
            note: `订单 #${orderId} 支付异常`,
          };
          showBanner("error", `剧本5 支付失败：${formatErrorMessage(payRes)}`);
          return;
        }
        setLifecycle("paid", `剧本5 · 订单 #${orderId} 已模拟支付 (${formatYuan(payRes.data?.amount_cents)})`);

        const refundRes = await apiFetch("POST", `/api/v1/orders/${orderId}/refund`);
        if (refundRes.status !== 200) {
          state.playbookResults.pb5 = {
            pass: false,
            badge: `FAIL · 退款 ${refundRes.status}`,
            note: `订单 #${orderId} 退款异常`,
          };
          showBanner("error", `剧本5 退款失败：${formatErrorMessage(refundRes)}`);
          return;
        }
        setLifecycle(
          "refunded",
          `剧本5 · 订单 #${orderId} 全额退款完成 (${formatYuan(refundRes.data?.amount_cents)})，正在使用临时管理员 Token 对账`
        );

        const adminLogin = await apiFetch("POST", "/api/v1/auth/demo-login", {
          body: { account: "admin" },
          suppressAuthReset: true,
          omitAuth: true,
        });
        const adminToken = adminLogin.ok ? adminLogin.data?.access_token : null;
        if (!adminToken) {
          state.playbookResults.pb5 = { pass: false, badge: "FAIL · 管理员登录", note: "admin 临时审计登录失败" };
          showBanner("error", `剧本5 临时管理员审计登录失败：${formatErrorMessage(adminLogin)}`);
          return;
        }
        let recRes = null;
        try {
          const [prodRes, ordRes, rec] = await Promise.all([
            apiFetch("GET", "/api/v1/admin/products", { tokenOverride: adminToken, suppressAuthReset: true }),
            apiFetch("GET", "/api/v1/admin/orders?page=1&page_size=10", { tokenOverride: adminToken, suppressAuthReset: true }),
            apiFetch("GET", "/api/v1/admin/reconciliation", { tokenOverride: adminToken, suppressAuthReset: true }),
          ]);
          recRes = rec;
          if (prodRes.ok && prodRes.data) renderAdminProducts(prodRes.data.items || []);
          if (ordRes.ok && ordRes.data) renderAdminOrders(ordRes.data);
          if (recRes.ok && recRes.data) renderReconciliation(recRes.data);
        } finally {
          await apiFetch("POST", "/api/v1/auth/logout", {
            tokenOverride: adminToken,
            suppressAuthReset: true,
          });
        }

        await Promise.all([loadProducts(), loadCustomerOrders()]);
        const consistent = Boolean(recRes?.ok && recRes.data?.consistent);
        const netPaidCents = Number(recRes?.data?.flows?.net_paid_cents ?? 0);
        const pass = consistent && createRes.status === 201 && payRes.status === 200 && refundRes.status === 200;
        state.pb5Receipt = { pass, consistent, netPaidCents, orderId };
        renderAdminSwitchHint();
        setLifecycle(
          "refunded",
          `剧本5 · 订单 #${orderId} 已退款并完成临时管理员对账 (consistent=${consistent})，student_a 会话已保留`
        );
        state.playbookResults.pb5 = {
          pass,
          badge: pass ? "PASS · 100% 守恒" : "FAIL · 对账异常",
          note: `单 #${orderId}: 201→支付200→退款200→consistent=${consistent}`,
        };
        showBanner(
          pass ? "ok" : "error",
          `剧本5 全闭环完成：订单 #${orderId} 已退款，管理员对账 consistent=${consistent} · 净支付 ${formatYuan(netPaidCents)}（已保留 student_a 买家会话，临时审计 Token 已自动吊销）`
        );
      }
    } finally {
      state.playbookRunningId = null;
      renderPlaybooks();
    }
  }

  async function runAllPlaybooks() {
    if (state.batchRunning || state.playbookRunningId) return;
    state.batchRunning = true;
    const btn = $("run-all-playbooks-btn");
    btn.disabled = true;
    const origText = btn.textContent;
    btn.textContent = "连跑中 (0/5)...";
    renderPlaybooks();
    try {
      for (let i = 0; i < PLAYBOOKS.length; i += 1) {
        btn.textContent = `连跑中 (${i + 1}/5)...`;
        await runPlaybook(PLAYBOOKS[i].id);
      }
      const passCount = PLAYBOOKS.filter((pb) => state.playbookResults[pb.id]?.pass).length;
      showBanner(
        passCount === PLAYBOOKS.length ? "ok" : "warn",
        `5 大核心剧本批量演练完成：${passCount} / ${PLAYBOOKS.length} PASS（已保留 student_a 买家会话，临时审计 Token 已自动吊销）`
      );
    } finally {
      state.batchRunning = false;
      btn.disabled = false;
      btn.textContent = origText;
      renderPlaybooks();
    }
  }

  /* ---------- Event Binding ---------- */

  function bindEvents() {
    // View switching
    $("tab-storefront").addEventListener("click", () => switchView("storefront"));
    $("tab-qa").addEventListener("click", () => switchView("qa"));

    // Account modal
    $("account-modal-btn").addEventListener("click", openAccountModal);
    $("session-badge").addEventListener("click", openAccountModal);
    $("hero-auth-btn").addEventListener("click", openAccountModal);
    $("account-modal-close").addEventListener("click", closeAccountModal);
    $("account-modal-backdrop").addEventListener("click", closeAccountModal);
    $("account-goto-qa-btn").addEventListener("click", () => {
      closeAccountModal();
      switchView("qa");
    });

    // Product Quick-View modal
    $("product-modal-close").addEventListener("click", closeProductModal);
    $("product-modal-backdrop").addEventListener("click", (evt) => {
      if (evt.target === $("product-modal-backdrop")) closeProductModal();
    });

    // Shopping bag drawer
    $("bag-trigger-btn").addEventListener("click", openBagDrawer);
    $("bag-close-btn").addEventListener("click", closeBagDrawer);
    $("bag-drawer-backdrop").addEventListener("click", closeBagDrawer);
    $("bag-guest-login-btn").addEventListener("click", () =>
      loginWithDemoAccount("student_a", $("bag-guest-login-btn"))
    );
    $("bag-quote-btn").addEventListener("click", handleBagQuote);
    $("bag-checkout-btn").addEventListener("click", handleBagCheckout);

    // Escape closes top overlay cleanly
    document.addEventListener("keydown", (evt) => {
      if (evt.key !== "Escape") return;
      if (state.productModalId !== null) {
        closeProductModal();
      } else if (state.accountModalOpen) {
        closeAccountModal();
      } else if (state.bagOpen) {
        closeBagDrawer();
      } else if (state.inspectorOpen) {
        setInspectorOpen(false);
      }
    });

    // Storefront toolbar filters
    const catBar = $("store-category-bar");
    if (catBar) {
      catBar.addEventListener("click", (evt) => {
        const btn = evt.target.closest("button");
        if (!btn) return;
        const cat = btn.getAttribute("data-category") || btn.getAttribute("data-cat") || "";
        if (!cat) return;
        state.storeFilter.category = cat;
        syncCategoryButtons();
        renderStorefrontProducts();
      });
    }
    $("store-search-input").addEventListener("input", (evt) => {
      state.storeFilter.search = evt.target.value || "";
      renderStorefrontProducts();
    });
    $("store-instock-only").addEventListener("change", (evt) => {
      state.storeFilter.inStockOnly = Boolean(evt.target.checked);
      renderStorefrontProducts();
    });

    // Storefront buyer order section
    $("store-guest-login-btn").addEventListener("click", () =>
      loginWithDemoAccount("student_a", $("store-guest-login-btn"))
    );
    $("store-admin-to-buyer-btn").addEventListener("click", () =>
      loginWithDemoAccount("student_a", $("store-admin-to-buyer-btn"))
    );
    $("store-admin-to-qa-btn").addEventListener("click", () => switchView("qa"));
    $("store-orders-refresh-btn").addEventListener("click", () => loadCustomerOrders($("store-orders-refresh-btn")));
    $("store-orders-prev-btn").addEventListener("click", () => {
      if (state.ordersPage > 1) {
        state.ordersPage -= 1;
        loadCustomerOrders($("store-orders-prev-btn"));
      }
    });
    $("store-orders-next-btn").addEventListener("click", () => {
      state.ordersPage += 1;
      loadCustomerOrders($("store-orders-next-btn"));
    });

    // QA header controls & batch playbooks
    $("xray-toggle-btn").addEventListener("click", toggleXray);
    $("run-all-playbooks-btn").addEventListener("click", runAllPlaybooks);
    $("switch-to-admin-btn").addEventListener("click", () =>
      loginWithDemoAccount("admin", $("switch-to-admin-btn"))
    );

    // QA Auth form & quick login / fill buttons
    $("login-form").addEventListener("submit", handleLogin);
    $("logout-btn").addEventListener("click", handleLogout);
    $("me-btn").addEventListener("click", async () => {
      const res = await apiFetch("GET", "/api/v1/auth/me", { button: $("me-btn") });
      if (res.ok && res.data) {
        showBanner("ok", `会话有效：${res.data.username} (${res.data.role}) [request_id=${res.requestId}]`, { autoHideMs: 3800 });
      } else {
        showBanner("error", formatErrorMessage(res));
      }
    });

    for (const btn of document.querySelectorAll("[data-demo-user]")) {
      btn.addEventListener("click", () => {
        $("username-input").value = btn.getAttribute("data-demo-user") || "";
        const passInput = $("password-input");
        passInput.value = "";
        passInput.placeholder = "手动输入密码测登录/401，或点右侧免密一键直登";
        passInput.focus();
        hideBanner();
      });
    }

    for (const btn of document.querySelectorAll("[data-quick-login]")) {
      btn.addEventListener("click", () => {
        const account = btn.getAttribute("data-quick-login") || "";
        loginWithDemoAccount(account, btn);
      });
    }

    // QA catalog & builder controls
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

    // QA customer orders table pagination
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

    // QA admin controls
    $("refresh-reconcile-btn").addEventListener("click", async () => {
      const res = await apiFetch("GET", "/api/v1/admin/reconciliation", { button: $("refresh-reconcile-btn") });
      if (res.ok && res.data) {
        renderReconciliation(res.data);
        showBanner("ok", `对账刷新完成：consistent=${res.data.consistent} [request_id=${res.requestId}]`, { autoHideMs: 3800 });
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

    // QA Dossier filters
    const dossierFilters = $("qa-dossier-filters");
    if (dossierFilters) {
      dossierFilters.addEventListener("click", (evt) => {
        const chip = evt.target.closest("button");
        if (!chip) return;
        const nextFilter = chip.getAttribute("data-filter") || "";
        if (!nextFilter) return;
        state.dossierFilter = nextFilter;
        renderDossier();
      });
    }

    // Floating Inspector controls
    $("inspector-fab").addEventListener("click", () => setInspectorOpen(!state.inspectorOpen));
    $("close-inspector-btn").addEventListener("click", () => setInspectorOpen(false));
    $("clear-inspector-btn").addEventListener("click", () => {
      state.traces = [];
      renderTraces();
    });
  }

  document.addEventListener("DOMContentLoaded", async () => {
    const SVG_NS = $("svg-sprite").namespaceURI;
    svgNamespace = SVG_NS;

    $("idempotency-key-input").value = generateKey();
    document.body.classList.toggle("mode-storefront", true);
    bindEvents();
    renderLifecycle();
    renderPlaybooks();
    renderDossier();
    syncAuthUI();
    renderTraces();
    switchView("storefront");
    await Promise.all([checkHealth(), loadProducts()]);
  });
})();
