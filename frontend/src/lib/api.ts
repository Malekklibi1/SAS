export type MenuItem = {
  id: string;
  category_id: string;
  name: string;
  description: string | null;
  price: string;
  dynamic_price: string | null;
  promo_label: string | null;
  stock_quantity: number;
  is_available: boolean;
};

export type PublicMenu = {
  table_id: string;
  tenant_name: string;
  table_number: string;
  menu_version: number;
  wifi_ssid: string | null;
  wifi_password: string | null;
  has_power_outlet: boolean;
  is_quiet_zone: boolean;
  minimum_spend_amount: string;
  promo_banner: string | null;
  recommended_pairings: RecommendedPairing[];
  categories: MenuCategory[];
  items: MenuItem[];
};

export type MenuCategory = {
  id: string;
  name: string;
  description: string | null;
  sort_order: number;
  is_active: boolean;
  created_at: string;
  updated_at: string;
};

export type ManagedMenuItem = MenuItem & {
  vat_rate: string;
  low_stock_threshold: number;
  sort_order: number;
  created_at: string;
  updated_at: string;
};

export type VenueMenuPreferences = {
  business_name: string;
  currency_code: "TND";
  price_scale: 3;
  default_vat_rate: string;
  default_fodec_rate: string;
  tax_stamp_amount: string;
  wifi_ssid: string | null;
  wifi_password: string | null;
};

export type MenuConfig = {
  menu_version: number;
  categories: MenuCategory[];
  items: ManagedMenuItem[];
  preferences: VenueMenuPreferences;
};

export type MenuItemMutation = {
  category_id: string;
  name: string;
  description: string | null;
  price: string;
  vat_rate: string;
  stock_quantity: number;
  low_stock_threshold: number;
  sort_order?: number;
  is_available: boolean;
};

export type RecommendedPairing = {
  source_item_id: string;
  paired_item_id: string;
  label: string;
  confidence: number;
};

export type PublicOrderLineInput = {
  menu_item_id: string;
  quantity: number;
  special_instructions?: string;
};

export type PublicOrderInput = {
  tenantSlug: string;
  tableNumber: string;
  qrToken: string;
  clientSessionToken: string;
  clientFingerprint: string;
  clientOrderId: string;
  items: PublicOrderLineInput[];
};

export type PublicOrderSession = {
  session_token: string;
  expires_at: string;
  max_orders_per_session: number;
};

export type PublicOrder = {
  id: string;
  client_order_id: string | null;
  table_number: string;
  order_status: "pending_verification" | "pending" | "cooking" | "served" | "paid";
  is_verified_by_manager: boolean;
  total_ht: string;
  total_tva: string;
  total_fodec: string;
  tax_stamp_amount: string;
  total_ttc: string;
  subtotal_amount: string;
  total_amount: string;
  created_at: string;
  items: Array<{
    id: string;
    menu_item_id: string;
    name: string;
    quantity: number;
    unit_price_ht: string;
    tva_rate: string;
    fodec_rate: string;
    item_status: "pending" | "cooking" | "served" | "canceled";
    special_instructions: string | null;
    line_total_ht: string;
    line_total_tva: string;
    line_total_fodec: string;
    line_total_ttc: string;
  }>;
};

export type OrderLifecycleStatus =
  | "pending_verification"
  | "verified_by_server"
  | "in_kitchen"
  | "ready"
  | "partially_paid"
  | "completed"
  | "cancelled";

export type WorkflowOrder = {
  id: string;
  tracking_hash: string;
  lifecycle_status: OrderLifecycleStatus;
  legacy_order_status: string;
  table_id: string;
  table_number: string;
  last_known_table_id: string | null;
  assigned_server_id: string | null;
  state_version: number;
  total_ht: string;
  total_tva: string;
  total_fodec: string;
  tax_stamp_amount: string;
  total_ttc: string;
  amount_paid: string;
  amount_outstanding: string;
  modification_flags: Array<Record<string, unknown>>;
  table_transfer_log: Array<Record<string, unknown>>;
  sub_invoices: Array<Record<string, unknown>>;
  created_at: string;
  updated_at: string;
  items: PublicOrder["items"];
};

export type WorkflowPaymentResponse = {
  order: WorkflowOrder;
  sub_invoice: Record<string, unknown>;
  change_due: string;
};

export type StockItem = {
  id: string;
  name: string;
  stock_quantity: number;
  is_available: boolean;
};

export type ActiveStaff = {
  worker_id: string;
  full_name: string;
  assigned_role: string;
  clock_in_time: string;
};

export type RevenuePoint = {
  period_start: string;
  revenue: string;
};

export type KitchenOrderEvent = {
  id: string;
  table_number: string;
  order_status: string;
  lifecycle_status: OrderLifecycleStatus | string;
  elapsed_seconds: number;
  urgency: "green" | "amber" | "red";
  flash: boolean;
  audio: {
    play?: boolean;
    sound?: string;
  };
  modification_callouts: Array<Record<string, unknown>>;
  items: Array<{
    id: string;
    name: string;
    quantity: number;
    item_status: string;
    special_instructions: string | null;
  }>;
};

export type AiGrowthInsight = {
  id: string;
  insight_type: "dynamic_pricing_event" | "inventory_liquidation" | "smart_upsell";
  trigger_context: Record<string, unknown>;
  recommended_action: string;
  potential_revenue_gain: string;
  status: "pending" | "applied" | "dismissed";
  created_at: string;
  applied_at: string | null;
};

export type CashShift = {
  id: string;
  user_id: string;
  opening_cash: string;
  closing_cash_calculated: string | null;
  closing_cash_actual: string | null;
  shift_status: "open" | "closed";
  opened_at: string;
  closed_at: string | null;
  z_report_hash: string | null;
};

export type ActiveShiftSnapshot = {
  shift: CashShift;
  cash_sales_total: string;
  digital_sales_total: string;
  expected_closing_cash: string;
};

export type CashShiftCloseResponse = {
  shift: CashShift;
  cash_sales_total: string;
  digital_sales_total: string;
  expected_closing_cash: string;
  discrepancy: string;
  z_report_payload: Record<string, string | number>;
};

export type ServiceTableStatus = {
  id: string;
  table_number: string;
  status: "vacant" | "active" | "bill_requested" | "emergency_call";
  active_order_count: number;
  oldest_order_seconds: number | null;
  active_order_id: string | null;
  lifecycle_status: OrderLifecycleStatus | null;
  assigned_server_id: string | null;
  claimed_by_me: boolean;
  state_version: number | null;
};

export type KitchenStreamPayload = {
  generated_at: string;
  tenant_id: string;
  orders: KitchenOrderEvent[];
};

export type TableAlertType =
  | "call_waiter"
  | "request_bill"
  | "request_charger_ios"
  | "request_charger_android";

export type ParkingAlertType = "chingal_approaching" | "blocking_car";

export type TableAlert = {
  id: string;
  table_id: string;
  table_number: string;
  alert_type: TableAlertType;
  status: "pending" | "resolved";
  created_at: string;
};

export type ParkingAlert = {
  id: string;
  alert_type: ParkingAlertType;
  message: string;
  created_at: string;
};

export type AlertStreamPayload = {
  generated_at: string;
  tenant_id: string;
  menu_version: number;
  table_alerts: TableAlert[];
  parking_alerts: ParkingAlert[];
};

export type TokenResponse = {
  access_token: string;
  token_type: "bearer";
};

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";
const DEMO_TENANT_SLUG = "demo";
const DEMO_MANAGER_EMAIL = "manager@demo.tn";
const DEMO_MANAGER_PASSWORD = "Admin123!";
const DEMO_QR_TOKEN = "demo-table-1-secure-token-please-rotate";
const DEMO_TOKEN = "local-demo-token";
const DEMO_NOW = "2026-07-11T12:00:00.000Z";
const DEMO_FOOD_CATEGORY = "demo-category-food";
const DEMO_DRINK_CATEGORY = "demo-category-drinks";
const DEMO_DESSERT_CATEGORY = "demo-category-desserts";

const demoMenuItems: MenuItem[] = [
  {
    id: "demo-item-ojja",
    category_id: DEMO_FOOD_CATEGORY,
    name: "Ojja Merguez",
    description: "Tomate, poivron, oeuf et merguez.",
    price: "18.500",
    dynamic_price: null,
    promo_label: null,
    stock_quantity: 9,
    is_available: true,
  },
  {
    id: "demo-item-brik",
    category_id: DEMO_FOOD_CATEGORY,
    name: "Brik Thon",
    description: "Malsouka croustillante, thon, oeuf et capres.",
    price: "7.500",
    dynamic_price: null,
    promo_label: null,
    stock_quantity: 4,
    is_available: true,
  },
  {
    id: "demo-item-citronnade",
    category_id: DEMO_DRINK_CATEGORY,
    name: "Citronnade Maison",
    description: "Citronnade tunisienne fraiche.",
    price: "5.000",
    dynamic_price: null,
    promo_label: null,
    stock_quantity: 18,
    is_available: true,
  },
  {
    id: "demo-item-cafe",
    category_id: DEMO_DRINK_CATEGORY,
    name: "Cafe Direct",
    description: "Cafe direct tunisien traditionnel.",
    price: "3.200",
    dynamic_price: null,
    promo_label: null,
    stock_quantity: 20,
    is_available: true,
  },
  {
    id: "demo-item-fondant",
    category_id: DEMO_DESSERT_CATEGORY,
    name: "Fondant Chocolat",
    description: "Fondant chocolat chaud.",
    price: "8.500",
    dynamic_price: "6.800",
    promo_label: "-20% Flash Promo",
    stock_quantity: 12,
    is_available: true,
  },
];

let demoMenuVersion = 1;
let demoMenuCategories: MenuCategory[] = [
  {
    id: DEMO_FOOD_CATEGORY,
    name: "Cuisine tunisienne",
    description: "Plats et casse-croûtes de la maison.",
    sort_order: 0,
    is_active: true,
    created_at: DEMO_NOW,
    updated_at: DEMO_NOW,
  },
  {
    id: DEMO_DRINK_CATEGORY,
    name: "Boissons",
    description: "Cafés et boissons fraîches.",
    sort_order: 1,
    is_active: true,
    created_at: DEMO_NOW,
    updated_at: DEMO_NOW,
  },
  {
    id: DEMO_DESSERT_CATEGORY,
    name: "Desserts",
    description: "Douceurs à partager.",
    sort_order: 2,
    is_active: true,
    created_at: DEMO_NOW,
    updated_at: DEMO_NOW,
  },
];
let demoManagedMenuItems: ManagedMenuItem[] = demoMenuItems.map((item, index) => ({
  ...item,
  vat_rate: "0.0700",
  low_stock_threshold: item.category_id === DEMO_DRINK_CATEGORY ? 8 : 5,
  sort_order: index,
  created_at: DEMO_NOW,
  updated_at: DEMO_NOW,
}));

function currentDemoMenuConfig(): MenuConfig {
  return {
    menu_version: demoMenuVersion,
    categories: [...demoMenuCategories].sort((first, second) => first.sort_order - second.sort_order),
    items: [...demoManagedMenuItems].sort((first, second) => first.sort_order - second.sort_order),
    preferences: {
      business_name: "Cafe Demo Tunis",
      currency_code: "TND",
      price_scale: 3,
      default_vat_rate: "0.0700",
      default_fodec_rate: "0.0100",
      tax_stamp_amount: "1.000",
      wifi_ssid: "CafeDemo-Fibre",
      wifi_password: "Tunis2026",
    },
  };
}

const demoInsights: AiGrowthInsight[] = [
  {
    id: "demo-insight-rush",
    insight_type: "dynamic_pricing_event",
    trigger_context: {
      event_name: "Derby Tunisien: EST vs CA",
      starts_in_hours: 2,
      target_tables: ["1", "2", "3", "4", "5"],
    },
    recommended_action: "+5 TND Dynamic Pricing Spend Surcharge pour les tables face aux ecrans.",
    potential_revenue_gain: "350.000",
    status: "pending",
    created_at: DEMO_NOW,
    applied_at: null,
  },
  {
    id: "demo-insight-liquidation",
    insight_type: "inventory_liquidation",
    trigger_context: {
      item_name: "Fondant Chocolat",
      stock_quantity: 12,
      sales_48h: 1,
    },
    recommended_action: "-20% Flash Promo sur Fondant Chocolat jusqu'a 18h.",
    potential_revenue_gain: "82.500",
    status: "pending",
    created_at: DEMO_NOW,
    applied_at: null,
  },
  {
    id: "demo-insight-upsell",
    insight_type: "smart_upsell",
    trigger_context: {
      source_item: "Cafe Direct",
      paired_item: "Fondant Chocolat",
      confidence: 0.78,
    },
    recommended_action: "Recommander Fondant Chocolat avec chaque Cafe Direct.",
    potential_revenue_gain: "64.000",
    status: "pending",
    created_at: DEMO_NOW,
    applied_at: null,
  },
];

function isDemoTenant(tenantSlug: string): boolean {
  return tenantSlug.toLowerCase() === DEMO_TENANT_SLUG;
}

function isNetworkFailure(error: unknown): boolean {
  return error instanceof TypeError || (error instanceof Error && /fetch failed|ECONNREFUSED/i.test(error.message));
}

function assertDemoToken(token: string): void {
  if (!token.startsWith(DEMO_TOKEN)) {
    throw new ApiError(401, "Session demo invalide.");
  }
}

function demoPublicMenu(input: { tableNumber: string; qrToken: string }): PublicMenu {
  if (input.qrToken !== DEMO_QR_TOKEN) {
    throw new ApiError(403, "QR token invalide.");
  }
  return {
    table_id: `demo-table-${input.tableNumber}`,
    tenant_name: "Cafe Demo Tunis",
    table_number: input.tableNumber,
    menu_version: demoMenuVersion,
    wifi_ssid: "CafeDemo-Fibre",
    wifi_password: "Tunis2026",
    has_power_outlet: true,
    is_quiet_zone: true,
    minimum_spend_amount: "5.000",
    promo_banner: "Derby ce soir: Forfait Rush actif sur les tables ecran.",
    recommended_pairings: [
      {
        source_item_id: "demo-item-cafe",
        paired_item_id: "demo-item-fondant",
        label: "Cafe Direct + Fondant Chocolat",
        confidence: 0.78,
      },
    ],
    categories: demoMenuCategories,
    items: demoManagedMenuItems.filter((item) => item.is_available && item.stock_quantity > 0),
  };
}

function demoPublicOrder(input: PublicOrderInput): PublicOrder {
  const selectedItems = input.items.map((item, index) => {
    const menuItem = demoManagedMenuItems.find((candidate) => candidate.id === item.menu_item_id);
    if (!menuItem) {
      throw new ApiError(422, "Article indisponible.");
    }
    const unitPrice = Number(menuItem.dynamic_price ?? menuItem.price);
    const lineHt = unitPrice * item.quantity;
    const lineTva = lineHt * 0.07;
    const lineFodec = lineHt * 0.01;
    return {
      id: `demo-order-line-${index + 1}`,
      menu_item_id: menuItem.id,
      name: menuItem.name,
      quantity: item.quantity,
      unit_price_ht: unitPrice.toFixed(3),
      tva_rate: "0.070",
      fodec_rate: "0.010",
      item_status: "pending" as const,
      special_instructions: item.special_instructions ?? null,
      line_total_ht: lineHt.toFixed(3),
      line_total_tva: lineTva.toFixed(3),
      line_total_fodec: lineFodec.toFixed(3),
      line_total_ttc: (lineHt + lineTva + lineFodec).toFixed(3),
    };
  });
  const totalHt = selectedItems.reduce((sum, item) => sum + Number(item.line_total_ht), 0);
  const totalTva = selectedItems.reduce((sum, item) => sum + Number(item.line_total_tva), 0);
  const totalFodec = selectedItems.reduce((sum, item) => sum + Number(item.line_total_fodec), 0);
  const totalTtc = totalHt + totalTva + totalFodec + 1;
  return {
    id: `demo-order-${input.clientOrderId}`,
    client_order_id: input.clientOrderId,
    table_number: input.tableNumber,
    order_status: "pending_verification",
    is_verified_by_manager: false,
    total_ht: totalHt.toFixed(3),
    total_tva: totalTva.toFixed(3),
    total_fodec: totalFodec.toFixed(3),
    tax_stamp_amount: "1.000",
    total_ttc: totalTtc.toFixed(3),
    subtotal_amount: totalHt.toFixed(3),
    total_amount: totalTtc.toFixed(3),
    created_at: new Date().toISOString(),
    items: selectedItems,
  };
}

function makeDemoWorkflowOrder(
  id: string,
  tableNumber: string,
  lifecycleStatus: OrderLifecycleStatus,
): WorkflowOrder {
  const publicOrder = demoPublicOrder({
    tenantSlug: "demo",
    tableNumber,
    qrToken: DEMO_QR_TOKEN,
    clientSessionToken: `demo-session-${tableNumber}`,
    clientFingerprint: `demo-fingerprint-${tableNumber}`,
    clientOrderId: id,
    items: [
      { menu_item_id: "demo-item-cafe", quantity: 2 },
      { menu_item_id: "demo-item-fondant", quantity: 1 },
    ],
  });
  return {
    id,
    tracking_hash: `demo-tracking-${id}`,
    lifecycle_status: lifecycleStatus,
    legacy_order_status: lifecycleStatus === "completed" ? "paid" : "served",
    table_id: `demo-table-${tableNumber}`,
    table_number: tableNumber,
    last_known_table_id: `demo-table-${tableNumber}`,
    assigned_server_id: null,
    state_version: 1,
    total_ht: publicOrder.total_ht,
    total_tva: publicOrder.total_tva,
    total_fodec: publicOrder.total_fodec,
    tax_stamp_amount: publicOrder.tax_stamp_amount,
    total_ttc: publicOrder.total_ttc,
    amount_paid: "0.000",
    amount_outstanding: publicOrder.total_ttc,
    modification_flags: [],
    table_transfer_log: [],
    sub_invoices: [],
    created_at: publicOrder.created_at,
    updated_at: publicOrder.created_at,
    items: publicOrder.items,
  };
}

function demoSubmitWorkflowOrder(input: PublicOrderInput): WorkflowOrder {
  const publicOrder = demoPublicOrder(input);
  const order: WorkflowOrder = {
    id: publicOrder.id,
    tracking_hash: `demo-tracking-${input.clientOrderId}`,
    lifecycle_status: "pending_verification",
    legacy_order_status: "pending_verification",
    table_id: `demo-table-${input.tableNumber}`,
    table_number: input.tableNumber,
    last_known_table_id: `demo-table-${input.tableNumber}`,
    assigned_server_id: null,
    state_version: 1,
    total_ht: publicOrder.total_ht,
    total_tva: publicOrder.total_tva,
    total_fodec: publicOrder.total_fodec,
    tax_stamp_amount: publicOrder.tax_stamp_amount,
    total_ttc: publicOrder.total_ttc,
    amount_paid: "0.000",
    amount_outstanding: publicOrder.total_ttc,
    modification_flags: [],
    table_transfer_log: [],
    sub_invoices: [],
    created_at: publicOrder.created_at,
    updated_at: publicOrder.created_at,
    items: publicOrder.items,
  };
  const existing = demoWorkflowOrders.find(
    (candidate) => candidate.tracking_hash === order.tracking_hash,
  );
  if (existing) return existing;
  demoWorkflowOrders = [...demoWorkflowOrders, order];
  return order;
}

let demoWorkflowOrders: WorkflowOrder[] = [
  makeDemoWorkflowOrder("demo-workflow-order-1", "1", "ready"),
  makeDemoWorkflowOrder("demo-workflow-order-2", "2", "partially_paid"),
];

function parseDemoBody(init?: RequestInit): Record<string, unknown> {
  if (!init?.body || typeof init.body !== "string") {
    return {};
  }
  return JSON.parse(init.body) as Record<string, unknown>;
}

function demoDashboardResponse<T>(path: string, init?: RequestInit): T {
  const method = init?.method?.toUpperCase() ?? "GET";
  const body = parseDemoBody(init);
  if (path === "/api/orders/checkout-queue") {
    let checkoutOrders = demoWorkflowOrders.filter((order) =>
      ["ready", "partially_paid"].includes(order.lifecycle_status),
    );
    if (!checkoutOrders.length) {
      const restoredOrder = makeDemoWorkflowOrder(
        `demo-workflow-order-${Date.now()}`,
        "1",
        "ready",
      );
      demoWorkflowOrders = [...demoWorkflowOrders, restoredOrder];
      checkoutOrders = [restoredOrder];
    }
    return checkoutOrders as T;
  }
  if (path.startsWith("/api/orders/") && method === "POST") {
    const [, , , orderId, action] = path.split("/");
    const current = demoWorkflowOrders.find((order) => order.id === orderId);
    if (!current) {
      throw new ApiError(404, "Commande introuvable.");
    }
    if (action === "claim") {
      const updated = {
        ...current,
        assigned_server_id: "demo-current-server",
        state_version: current.state_version + 1,
        updated_at: new Date().toISOString(),
      } satisfies WorkflowOrder;
      demoWorkflowOrders = demoWorkflowOrders.map((order) => (order.id === orderId ? updated : order));
      return updated as T;
    }
    if (action === "server-verify") {
      const updated = {
        ...current,
        lifecycle_status: "verified_by_server" as const,
        state_version: current.state_version + 1,
        updated_at: new Date().toISOString(),
      } satisfies WorkflowOrder;
      demoWorkflowOrders = demoWorkflowOrders.map((order) => (order.id === orderId ? updated : order));
      return {
        order: updated,
        kitchen_event: { queued: true, audio: true, event: "order_verified" },
        print_queue_id: `demo-print-${Date.now()}`,
      } as T;
    }
    if (action === "kitchen-accept") {
      const updated = {
        ...current,
        lifecycle_status: "in_kitchen" as const,
        state_version: current.state_version + 1,
        updated_at: new Date().toISOString(),
      } satisfies WorkflowOrder;
      demoWorkflowOrders = demoWorkflowOrders.map((order) => (order.id === orderId ? updated : order));
      return updated as T;
    }
    if (action === "transfer-table") {
      const targetTableId = String(body.target_table_id);
      const targetTableNumber = targetTableId.replace("demo-table-", "");
      const updated = {
        ...current,
        last_known_table_id: current.table_id,
        table_id: targetTableId,
        table_number: targetTableNumber,
        state_version: current.state_version + 1,
        table_transfer_log: [
          ...current.table_transfer_log,
          { from_table_id: current.table_id, to_table_id: targetTableId, created_at: new Date().toISOString() },
        ],
        updated_at: new Date().toISOString(),
      } satisfies WorkflowOrder;
      demoWorkflowOrders = demoWorkflowOrders.map((order) => (order.id === orderId ? updated : order));
      return updated as T;
    }
    if (action === "payments") {
      const amount = Number(body.amount_ttc);
      const received = Number(body.received_amount ?? amount);
      const outstanding = Math.max(0, Number(current.amount_outstanding) - amount);
      const invoice = {
        sub_invoice_id: `demo-invoice-${Date.now()}`,
        amount_ttc: amount.toFixed(3),
        received_amount: received.toFixed(3),
        change_due: Math.max(0, received - amount).toFixed(3),
        payment_method: String(body.payment_method),
      };
      const updated = {
        ...current,
        lifecycle_status: outstanding === 0 ? "completed" as const : "partially_paid" as const,
        amount_paid: (Number(current.amount_paid) + amount).toFixed(3),
        amount_outstanding: outstanding.toFixed(3),
        sub_invoices: [...current.sub_invoices, invoice],
        state_version: current.state_version + 1,
        updated_at: new Date().toISOString(),
      } satisfies WorkflowOrder;
      demoWorkflowOrders = demoWorkflowOrders.map((order) => (order.id === orderId ? updated : order));
      return { order: updated, sub_invoice: invoice, change_due: invoice.change_due } as T;
    }
  }
  if (path.startsWith("/api/orders/") && path.endsWith("/modify") && method === "PUT") {
    const orderId = path.split("/")[3];
    const current = demoWorkflowOrders.find((order) => order.id === orderId);
    if (!current) throw new ApiError(404, "Commande introuvable.");
    const updated = {
      ...current,
      state_version: current.state_version + 1,
      modification_flags: [
        ...current.modification_flags,
        { event: "order_modified", reason: body.reason, kitchen_callout: current.lifecycle_status === "in_kitchen" },
      ],
      updated_at: new Date().toISOString(),
    } satisfies WorkflowOrder;
    demoWorkflowOrders = demoWorkflowOrders.map((order) => (order.id === orderId ? updated : order));
    return updated as T;
  }
  if (path === "/api/menu/config") {
    return currentDemoMenuConfig() as T;
  }
  if (path === "/api/menu/categories" && method === "POST") {
    const now = new Date().toISOString();
    const category: MenuCategory = {
      id: `demo-category-${Date.now()}`,
      name: String(body.name ?? "Nouvelle catégorie"),
      description: body.description ? String(body.description) : null,
      sort_order:
        typeof body.sort_order === "number"
          ? body.sort_order
          : Math.max(-1, ...demoMenuCategories.map((entry) => entry.sort_order)) + 1,
      is_active: true,
      created_at: now,
      updated_at: now,
    };
    demoMenuCategories = [...demoMenuCategories, category];
    demoMenuVersion += 1;
    return category as T;
  }
  if (path.startsWith("/api/menu/categories/") && method === "PUT") {
    const categoryId = decodeURIComponent(path.split("/")[4]);
    const current = demoMenuCategories.find((category) => category.id === categoryId);
    if (!current) {
      throw new ApiError(404, "Catégorie introuvable.");
    }
    const updated: MenuCategory = {
      ...current,
      ...(body as Partial<MenuCategory>),
      updated_at: new Date().toISOString(),
    };
    demoMenuCategories = demoMenuCategories.map((category) =>
      category.id === categoryId ? updated : category,
    );
    demoMenuVersion += 1;
    return updated as T;
  }
  if (path.startsWith("/api/menu/categories/") && method === "DELETE") {
    const categoryId = decodeURIComponent(path.split("/")[4]);
    if (demoManagedMenuItems.some((item) => item.category_id === categoryId)) {
      throw new ApiError(409, "Déplacez ou supprimez les articles de cette catégorie.");
    }
    demoMenuCategories = demoMenuCategories.filter((category) => category.id !== categoryId);
    demoMenuVersion += 1;
    return null as T;
  }
  if (path === "/api/menu/items" && method === "POST") {
    const now = new Date().toISOString();
    const item: ManagedMenuItem = {
      id: `demo-item-${Date.now()}`,
      category_id: String(body.category_id),
      name: String(body.name),
      description: body.description ? String(body.description) : null,
      price: Number(body.price).toFixed(3),
      dynamic_price: null,
      promo_label: null,
      vat_rate: Number(body.vat_rate ?? 0.07).toFixed(4),
      stock_quantity: Number(body.stock_quantity ?? 0),
      low_stock_threshold: Number(body.low_stock_threshold ?? 5),
      sort_order: Number(body.sort_order ?? demoManagedMenuItems.length),
      is_available: Boolean(body.is_available ?? true),
      created_at: now,
      updated_at: now,
    };
    demoManagedMenuItems = [...demoManagedMenuItems, item];
    demoMenuVersion += 1;
    return item as T;
  }
  if (path.startsWith("/api/menu/items/") && method === "PUT") {
    const itemId = decodeURIComponent(path.split("/")[4]);
    const current = demoManagedMenuItems.find((item) => item.id === itemId);
    if (!current) {
      throw new ApiError(404, "Article introuvable.");
    }
    const updated: ManagedMenuItem = {
      ...current,
      ...(body as Partial<ManagedMenuItem>),
      price: body.price === undefined ? current.price : Number(body.price).toFixed(3),
      vat_rate: body.vat_rate === undefined ? current.vat_rate : Number(body.vat_rate).toFixed(4),
      updated_at: new Date().toISOString(),
    };
    demoManagedMenuItems = demoManagedMenuItems.map((item) => (item.id === itemId ? updated : item));
    demoMenuVersion += 1;
    return updated as T;
  }
  if (path.startsWith("/api/menu/items/") && method === "DELETE") {
    const itemId = decodeURIComponent(path.split("/")[4]);
    demoManagedMenuItems = demoManagedMenuItems.filter((item) => item.id !== itemId);
    demoMenuVersion += 1;
    return null as T;
  }
  if (path.startsWith("/metrics/revenue")) {
    return [
      { period_start: "2026-07-05T00:00:00.000Z", revenue: "240.500" },
      { period_start: "2026-07-06T00:00:00.000Z", revenue: "318.900" },
      { period_start: "2026-07-07T00:00:00.000Z", revenue: "286.100" },
      { period_start: "2026-07-08T00:00:00.000Z", revenue: "402.750" },
      { period_start: "2026-07-09T00:00:00.000Z", revenue: "366.400" },
      { period_start: "2026-07-10T00:00:00.000Z", revenue: "511.250" },
      { period_start: "2026-07-11T00:00:00.000Z", revenue: "624.700" },
    ] satisfies RevenuePoint[] as T;
  }
  if (path === "/stock/live") {
    return demoManagedMenuItems.map((item) => ({
      id: item.id,
      name: item.name,
      stock_quantity: item.stock_quantity,
      is_available: item.is_available,
    })) satisfies StockItem[] as T;
  }
  if (path === "/workers/active") {
    return [
      {
        worker_id: "demo-worker-amina",
        full_name: "Amina Ben Salem",
        assigned_role: "waiter",
        clock_in_time: "2026-07-11T08:15:00.000Z",
      },
      {
        worker_id: "demo-worker-sami",
        full_name: "Sami Trabelsi",
        assigned_role: "cashier",
        clock_in_time: "2026-07-11T09:00:00.000Z",
      },
      {
        worker_id: "demo-worker-nour",
        full_name: "Nour Jlassi",
        assigned_role: "admin",
        clock_in_time: "2026-07-11T09:30:00.000Z",
      },
    ] satisfies ActiveStaff[] as T;
  }
  if (path === "/api/insights/active") {
    return demoInsights as T;
  }
  if (path.startsWith("/api/insights/") && path.endsWith("/apply")) {
    const insightId = path.split("/")[3];
    const insight = demoInsights.find((candidate) => candidate.id === insightId) ?? demoInsights[0];
    return { ...insight, status: "applied", applied_at: new Date().toISOString() } satisfies AiGrowthInsight as T;
  }
  if (path === "/shifts/active") {
    return {
      shift: {
        id: "demo-shift-open",
        user_id: "demo-admin-manager",
        opening_cash: "120.000",
        closing_cash_calculated: null,
        closing_cash_actual: null,
        shift_status: "open",
        opened_at: "2026-07-11T08:00:00.000Z",
        closed_at: null,
        z_report_hash: null,
      },
      cash_sales_total: "286.700",
      digital_sales_total: "338.000",
      expected_closing_cash: "406.700",
    } satisfies ActiveShiftSnapshot as T;
  }
  if (path === "/shifts/close") {
    return {
      shift: {
        id: "demo-shift-open",
        user_id: "demo-admin-manager",
        opening_cash: "120.000",
        closing_cash_calculated: "406.700",
        closing_cash_actual: "406.700",
        shift_status: "closed",
        opened_at: "2026-07-11T08:00:00.000Z",
        closed_at: new Date().toISOString(),
        z_report_hash: "demo-z-report-sha256-locked",
      },
      cash_sales_total: "286.700",
      digital_sales_total: "338.000",
      expected_closing_cash: "406.700",
      discrepancy: "0.000",
      z_report_payload: {
        tenant: "demo",
        total_ttc: "624.700",
        timbre_fiscal: "17.000",
      },
    } satisfies CashShiftCloseResponse as T;
  }
  if (path === "/tables/service-grid") {
    return [
      { id: "demo-table-1", table_number: "1", status: "active", active_order_count: 2, oldest_order_seconds: 420, active_order_id: "demo-workflow-order-1", lifecycle_status: "ready", assigned_server_id: null, claimed_by_me: false, state_version: 1 },
      { id: "demo-table-2", table_number: "2", status: "bill_requested", active_order_count: 1, oldest_order_seconds: 760, active_order_id: "demo-workflow-order-2", lifecycle_status: "partially_paid", assigned_server_id: "demo-worker-amina", claimed_by_me: false, state_version: 1 },
      { id: "demo-table-3", table_number: "3", status: "emergency_call", active_order_count: 1, oldest_order_seconds: 980, active_order_id: "demo-workflow-order-3", lifecycle_status: "in_kitchen", assigned_server_id: null, claimed_by_me: false, state_version: 1 },
      { id: "demo-table-4", table_number: "4", status: "vacant", active_order_count: 0, oldest_order_seconds: null, active_order_id: null, lifecycle_status: null, assigned_server_id: null, claimed_by_me: false, state_version: null },
      { id: "demo-table-5", table_number: "5", status: "active", active_order_count: 3, oldest_order_seconds: 180, active_order_id: "demo-workflow-order-5", lifecycle_status: "pending_verification", assigned_server_id: null, claimed_by_me: false, state_version: 1 },
    ] satisfies ServiceTableStatus[] as T;
  }
  if (path.startsWith("/table-alerts/")) {
    return {
      id: path.split("/")[2],
      table_id: "demo-table-1",
      table_number: "1",
      alert_type: "call_waiter",
      status: "resolved",
      created_at: new Date().toISOString(),
    } satisfies TableAlert as T;
  }
  if (path.startsWith("/kitchen/orders/") && path.endsWith("/ready")) {
    return { order_id: path.split("/")[3], order_status: "served" } as T;
  }
  throw new ApiError(404, "Endpoint demo non simule.");
}

export function buildKitchenStreamUrl(tenantSlug: string, token: string): string {
  const url = new URL("/kitchen/stream", API_BASE_URL);
  url.searchParams.set("tenant_slug", tenantSlug);
  url.searchParams.set("access_token", token);
  return url.toString();
}

export function buildManagerAlertStreamUrl(tenantSlug: string, token: string): string {
  const url = new URL("/alerts/stream", API_BASE_URL);
  url.searchParams.set("tenant_slug", tenantSlug);
  url.searchParams.set("access_token", token);
  return url.toString();
}

export function buildOrderWorkflowStreamUrl(tenantSlug: string, token: string): string {
  const url = new URL("/api/orders/stream", API_BASE_URL);
  url.searchParams.set("tenant_slug", tenantSlug);
  url.searchParams.set("access_token", token);
  return url.toString();
}

export function buildPublicAlertStreamUrl(input: {
  tenantSlug: string;
  tableId: string;
  clientSessionToken: string;
  clientFingerprint: string;
}): string {
  const url = new URL("/alerts/stream", API_BASE_URL);
  url.searchParams.set("tenant_slug", input.tenantSlug);
  url.searchParams.set("table_id", input.tableId);
  url.searchParams.set("client_session_token", input.clientSessionToken);
  url.searchParams.set("client_fingerprint", input.clientFingerprint);
  return url.toString();
}

async function parseJson<T>(response: Response): Promise<T> {
  const payload = (await response.json().catch(() => null)) as { detail?: string } | T | null;
  if (!response.ok) {
    const message =
      payload && typeof payload === "object" && "detail" in payload && payload.detail
        ? payload.detail
        : "Request failed.";
    throw new ApiError(response.status, message);
  }
  return payload as T;
}

export async function fetchPublicMenu(input: {
  tenantSlug: string;
  tableNumber: string;
  qrToken: string;
}): Promise<PublicMenu> {
  const url = new URL(`/public/table/${encodeURIComponent(input.tableNumber)}/menu`, API_BASE_URL);
  url.searchParams.set("qr_token", input.qrToken);

  try {
    const response = await fetch(url, {
      cache: "no-store",
      headers: {
        "x-tenant-slug": input.tenantSlug,
      },
    });

    return parseJson<PublicMenu>(response);
  } catch (error) {
    if (isDemoTenant(input.tenantSlug) && isNetworkFailure(error)) {
      return demoPublicMenu(input);
    }
    throw error;
  }
}

export async function createPublicOrderSession(input: {
  tenantSlug: string;
  tableNumber: string;
  qrToken: string;
  clientFingerprint: string;
}): Promise<PublicOrderSession> {
  try {
    const response = await fetch(
      `${API_BASE_URL}/public/table/${encodeURIComponent(input.tableNumber)}/session`,
      {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "x-tenant-slug": input.tenantSlug,
        },
        body: JSON.stringify({
          qr_token: input.qrToken,
          client_fingerprint: input.clientFingerprint,
        }),
      },
    );

    return parseJson<PublicOrderSession>(response);
  } catch (error) {
    if (isDemoTenant(input.tenantSlug) && isNetworkFailure(error) && input.qrToken === DEMO_QR_TOKEN) {
      return {
        session_token: `demo-session-${input.tableNumber}-${input.clientFingerprint.slice(0, 8)}`,
        expires_at: new Date(Date.now() + 1000 * 60 * 60 * 4).toISOString(),
        max_orders_per_session: 8,
      };
    }
    throw error;
  }
}

export async function submitWorkflowOrder(input: PublicOrderInput): Promise<WorkflowOrder> {
  if (isDemoTenant(input.tenantSlug) && input.qrToken === DEMO_QR_TOKEN) {
    return demoSubmitWorkflowOrder(input);
  }
  try {
    const response = await fetch(
      `${API_BASE_URL}/api/orders/client-submit`,
      {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "x-tenant-slug": input.tenantSlug,
          "x-client-fingerprint": input.clientFingerprint,
        },
        body: JSON.stringify({
          table_number: input.tableNumber,
          qr_token: input.qrToken,
          client_session_token: input.clientSessionToken,
          client_mutation_id: input.clientOrderId,
          client_fingerprint: input.clientFingerprint,
          items: input.items,
        }),
      },
    );

    return parseJson<WorkflowOrder>(response);
  } catch (error) {
    if (isDemoTenant(input.tenantSlug) && isNetworkFailure(error) && input.qrToken === DEMO_QR_TOKEN) {
      return demoSubmitWorkflowOrder(input);
    }
    throw error;
  }
}

export async function placePublicOrder(input: PublicOrderInput): Promise<PublicOrder> {
  const order = await submitWorkflowOrder(input);
  return {
    id: order.id,
    client_order_id: input.clientOrderId,
    table_number: order.table_number,
    order_status: order.legacy_order_status as PublicOrder["order_status"],
    is_verified_by_manager: order.lifecycle_status !== "pending_verification",
    total_ht: order.total_ht,
    total_tva: order.total_tva,
    total_fodec: order.total_fodec,
    tax_stamp_amount: order.tax_stamp_amount,
    total_ttc: order.total_ttc,
    subtotal_amount: order.total_ht,
    total_amount: order.total_ttc,
    created_at: order.created_at,
    items: order.items,
  };
}

export async function trackWorkflowOrder(input: {
  tenantSlug: string;
  orderId: string;
  trackingHash: string;
}): Promise<WorkflowOrder> {
  if (isDemoTenant(input.tenantSlug)) {
    const demoOrder = demoWorkflowOrders.find(
      (order) => order.id === input.orderId && order.tracking_hash === input.trackingHash,
    );
    if (demoOrder) return demoOrder;
  }
  const url = new URL(`/api/orders/${encodeURIComponent(input.orderId)}/track`, API_BASE_URL);
  url.searchParams.set("tracking_hash", input.trackingHash);
  const response = await fetch(url, {
    cache: "no-store",
    headers: { "x-tenant-slug": input.tenantSlug },
  });
  return parseJson<WorkflowOrder>(response);
}

export async function createTableAlert(input: {
  tenantSlug: string;
  tableId: string;
  alertType: TableAlertType;
  clientSessionToken: string;
  clientFingerprint: string;
}): Promise<TableAlert> {
  try {
    const response = await fetch(`${API_BASE_URL}/tables/${encodeURIComponent(input.tableId)}/alert`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "x-tenant-slug": input.tenantSlug,
      },
      body: JSON.stringify({
        alert_type: input.alertType,
        client_session_token: input.clientSessionToken,
        client_fingerprint: input.clientFingerprint,
      }),
    });

    return parseJson<TableAlert>(response);
  } catch (error) {
    if (isDemoTenant(input.tenantSlug) && isNetworkFailure(error)) {
      return {
        id: `demo-alert-${Date.now()}`,
        table_id: input.tableId,
        table_number: input.tableId.replace("demo-table-", ""),
        alert_type: input.alertType,
        status: "pending",
        created_at: new Date().toISOString(),
      };
    }
    throw error;
  }
}

export async function broadcastParkingAlert(input: {
  tenantSlug: string;
  alertType: ParkingAlertType;
  message: string;
  connectedBssid?: string;
  gatewayPublicIp?: string;
}): Promise<ParkingAlert> {
  try {
    const response = await fetch(`${API_BASE_URL}/parking/broadcast`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "x-tenant-slug": input.tenantSlug,
        ...(input.gatewayPublicIp ? { "x-gateway-public-ip": input.gatewayPublicIp } : {}),
      },
      body: JSON.stringify({
        alert_type: input.alertType,
        message: input.message,
        connected_bssid: input.connectedBssid,
        gateway_public_ip: input.gatewayPublicIp,
      }),
    });

    return parseJson<ParkingAlert>(response);
  } catch (error) {
    if (isDemoTenant(input.tenantSlug) && isNetworkFailure(error)) {
      return {
        id: `demo-parking-${Date.now()}`,
        alert_type: input.alertType,
        message: input.message,
        created_at: new Date().toISOString(),
      };
    }
    throw error;
  }
}

export async function loginManager(input: {
  tenantSlug: string;
  email: string;
  password: string;
}): Promise<TokenResponse> {
  try {
    const response = await fetch(`${API_BASE_URL}/auth/admin/login`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "x-tenant-slug": input.tenantSlug,
      },
      body: JSON.stringify({
        email: input.email,
        password: input.password,
      }),
    });

    return parseJson<TokenResponse>(response);
  } catch (error) {
    if (
      isDemoTenant(input.tenantSlug) &&
      isNetworkFailure(error) &&
      input.email.toLowerCase() === DEMO_MANAGER_EMAIL &&
      input.password === DEMO_MANAGER_PASSWORD
    ) {
      return {
        access_token: `${DEMO_TOKEN}-${Date.now()}`,
        token_type: "bearer",
      };
    }
    throw error;
  }
}

export async function managerFetch<T>(
  tenantSlug: string,
  token: string,
  path: string,
  init?: RequestInit,
): Promise<T> {
  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: {
        ...(init?.headers ?? {}),
        authorization: `Bearer ${token}`,
        "x-tenant-slug": tenantSlug,
      },
    });

    return parseJson<T>(response);
  } catch (error) {
    if (isDemoTenant(tenantSlug) && isNetworkFailure(error)) {
      assertDemoToken(token);
      return demoDashboardResponse<T>(path, init);
    }
    throw error;
  }
}

function invalidateMenuClients(tenantSlug: string): void {
  if (typeof window === "undefined") {
    return;
  }
  const invalidatedAt = new Date().toISOString();
  window.localStorage.setItem(`menu-invalidated:${tenantSlug}`, invalidatedAt);
  window.dispatchEvent(
    new CustomEvent("sas:menu-invalidated", { detail: { tenantSlug, invalidatedAt } }),
  );
}

export async function fetchManagerMenuConfig(input: {
  tenantSlug: string;
  token: string;
}): Promise<MenuConfig> {
  return managerFetch<MenuConfig>(input.tenantSlug, input.token, "/api/menu/config");
}

export async function createManagerMenuCategory(input: {
  tenantSlug: string;
  token: string;
  name: string;
  description?: string | null;
}): Promise<MenuCategory> {
  const category = await managerFetch<MenuCategory>(
    input.tenantSlug,
    input.token,
    "/api/menu/categories",
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ name: input.name, description: input.description ?? null }),
    },
  );
  invalidateMenuClients(input.tenantSlug);
  return category;
}

export async function updateManagerMenuCategory(input: {
  tenantSlug: string;
  token: string;
  categoryId: string;
  changes: Partial<Pick<MenuCategory, "name" | "description" | "sort_order">>;
}): Promise<MenuCategory> {
  const category = await managerFetch<MenuCategory>(
    input.tenantSlug,
    input.token,
    `/api/menu/categories/${encodeURIComponent(input.categoryId)}`,
    {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(input.changes),
    },
  );
  invalidateMenuClients(input.tenantSlug);
  return category;
}

export async function deleteManagerMenuCategory(input: {
  tenantSlug: string;
  token: string;
  categoryId: string;
}): Promise<void> {
  await managerFetch<null>(
    input.tenantSlug,
    input.token,
    `/api/menu/categories/${encodeURIComponent(input.categoryId)}`,
    { method: "DELETE" },
  );
  invalidateMenuClients(input.tenantSlug);
}

export async function createManagerMenuItem(input: {
  tenantSlug: string;
  token: string;
  item: MenuItemMutation;
}): Promise<ManagedMenuItem> {
  const item = await managerFetch<ManagedMenuItem>(
    input.tenantSlug,
    input.token,
    "/api/menu/items",
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(input.item),
    },
  );
  invalidateMenuClients(input.tenantSlug);
  return item;
}

export async function updateManagerMenuItem(input: {
  tenantSlug: string;
  token: string;
  itemId: string;
  changes: Partial<MenuItemMutation>;
}): Promise<ManagedMenuItem> {
  const item = await managerFetch<ManagedMenuItem>(
    input.tenantSlug,
    input.token,
    `/api/menu/items/${encodeURIComponent(input.itemId)}`,
    {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(input.changes),
    },
  );
  invalidateMenuClients(input.tenantSlug);
  return item;
}

export async function deleteManagerMenuItem(input: {
  tenantSlug: string;
  token: string;
  itemId: string;
}): Promise<void> {
  await managerFetch<null>(
    input.tenantSlug,
    input.token,
    `/api/menu/items/${encodeURIComponent(input.itemId)}`,
    { method: "DELETE" },
  );
  invalidateMenuClients(input.tenantSlug);
}

export async function claimWorkflowOrder(input: {
  tenantSlug: string;
  token: string;
  orderId: string;
}): Promise<WorkflowOrder> {
  return managerFetch<WorkflowOrder>(
    input.tenantSlug,
    input.token,
    `/api/orders/${encodeURIComponent(input.orderId)}/claim`,
    { method: "POST" },
  );
}

export async function verifyWorkflowOrder(input: {
  tenantSlug: string;
  token: string;
  orderId: string;
}): Promise<{ order: WorkflowOrder; kitchen_event: Record<string, boolean | string>; print_queue_id: string | null }> {
  return managerFetch(
    input.tenantSlug,
    input.token,
    `/api/orders/${encodeURIComponent(input.orderId)}/server-verify`,
    { method: "POST" },
  );
}

export async function acceptWorkflowOrderInKitchen(input: {
  tenantSlug: string;
  token: string;
  orderId: string;
}): Promise<WorkflowOrder> {
  return managerFetch<WorkflowOrder>(
    input.tenantSlug,
    input.token,
    `/api/orders/${encodeURIComponent(input.orderId)}/kitchen-accept`,
    { method: "POST" },
  );
}

export async function modifyWorkflowOrder(input: {
  tenantSlug: string;
  token: string;
  orderId: string;
  expectedStateVersion: number;
  reason: string;
  mutations: Array<{
    action: "set_quantity" | "cancel" | "swap";
    order_item_id: string;
    quantity?: number;
    replacement_menu_item_id?: string;
  }>;
}): Promise<WorkflowOrder> {
  return managerFetch<WorkflowOrder>(
    input.tenantSlug,
    input.token,
    `/api/orders/${encodeURIComponent(input.orderId)}/modify`,
    {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        expected_state_version: input.expectedStateVersion,
        reason: input.reason,
        mutations: input.mutations,
      }),
    },
  );
}

export async function transferWorkflowOrder(input: {
  tenantSlug: string;
  token: string;
  orderId: string;
  targetTableId: string;
  expectedStateVersion: number;
  reason: string;
}): Promise<WorkflowOrder> {
  return managerFetch<WorkflowOrder>(
    input.tenantSlug,
    input.token,
    `/api/orders/${encodeURIComponent(input.orderId)}/transfer-table`,
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        target_table_id: input.targetTableId,
        expected_state_version: input.expectedStateVersion,
        reason: input.reason,
      }),
    },
  );
}

export async function fetchCheckoutQueue(input: {
  tenantSlug: string;
  token: string;
}): Promise<WorkflowOrder[]> {
  return managerFetch<WorkflowOrder[]>(
    input.tenantSlug,
    input.token,
    "/api/orders/checkout-queue",
  );
}

export async function payWorkflowOrder(input: {
  tenantSlug: string;
  token: string;
  orderId: string;
  amountTtc: string;
  receivedAmount?: string;
  paymentMethod: "cash" | "digital";
  selectedOrderItemIds: string[];
  expectedStateVersion: number;
}): Promise<WorkflowPaymentResponse> {
  return managerFetch<WorkflowPaymentResponse>(
    input.tenantSlug,
    input.token,
    `/api/orders/${encodeURIComponent(input.orderId)}/payments`,
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        amount_ttc: input.amountTtc,
        received_amount: input.receivedAmount,
        payment_method: input.paymentMethod,
        selected_order_item_ids: input.selectedOrderItemIds,
        expected_state_version: input.expectedStateVersion,
      }),
    },
  );
}

export async function resolveTableAlert(input: {
  tenantSlug: string;
  token: string;
  alertId: string;
}): Promise<TableAlert> {
  return managerFetch<TableAlert>(
    input.tenantSlug,
    input.token,
    `/table-alerts/${encodeURIComponent(input.alertId)}/resolve`,
    { method: "PATCH" },
  );
}

export async function applyGrowthInsight(input: {
  tenantSlug: string;
  token: string;
  insightId: string;
}): Promise<AiGrowthInsight> {
  return managerFetch<AiGrowthInsight>(
    input.tenantSlug,
    input.token,
    `/api/insights/${encodeURIComponent(input.insightId)}/apply`,
    { method: "POST" },
  );
}

export async function closeCashShift(input: {
  tenantSlug: string;
  token: string;
  closingCashActual: string;
}): Promise<CashShiftCloseResponse> {
  return managerFetch<CashShiftCloseResponse>(input.tenantSlug, input.token, "/shifts/close", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ closing_cash_actual: input.closingCashActual }),
  });
}

export async function markKitchenOrderReady(input: {
  tenantSlug: string;
  token: string;
  orderId: string;
}): Promise<{ order_id: string; order_status: "served" }> {
  return managerFetch<{ order_id: string; order_status: "served" }>(
    input.tenantSlug,
    input.token,
    `/kitchen/orders/${encodeURIComponent(input.orderId)}/ready`,
    { method: "POST" },
  );
}

export async function fetchServiceTableGrid(input: {
  tenantSlug: string;
  token: string;
  connectedBssid?: string;
  gatewayPublicIp?: string;
}): Promise<ServiceTableStatus[]> {
  return managerFetch<ServiceTableStatus[]>(input.tenantSlug, input.token, "/tables/service-grid", {
    headers: {
      ...(input.connectedBssid ? { "x-connected-bssid": input.connectedBssid } : {}),
      ...(input.gatewayPublicIp ? { "x-gateway-public-ip": input.gatewayPublicIp } : {}),
    },
  });
}
