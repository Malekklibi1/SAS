"use client";

import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  BarChart3,
  Bell,
  BrainCircuit,
  Check,
  Clock3,
  LockKeyhole,
  LogOut,
  Pencil,
  Plus,
  RefreshCw,
  ReceiptText,
  Save,
  ShieldCheck,
  Smartphone,
  Sparkles,
  Trash2,
  TrendingUp,
  Utensils,
  Users,
  WalletCards,
  Warehouse,
  X,
} from "lucide-react";

import type {
  ActiveShiftSnapshot,
  ActiveStaff,
  AiGrowthInsight,
  AlertStreamPayload,
  ManagedMenuItem,
  MenuConfig,
  MenuItemMutation,
  RevenuePoint,
  StockItem,
  TableAlert,
  WorkflowOrder,
} from "@/lib/api";
import {
  ApiError,
  applyGrowthInsight,
  buildManagerAlertStreamUrl,
  closeCashShift,
  createManagerMenuCategory,
  createManagerMenuItem,
  deleteManagerMenuCategory,
  deleteManagerMenuItem,
  fetchManagerMenuConfig,
  fetchCheckoutQueue,
  loginManager,
  managerFetch,
  payWorkflowOrder,
  resolveTableAlert,
  updateManagerMenuCategory,
  updateManagerMenuItem,
} from "@/lib/api";
import { formatTime, formatTnd } from "@/lib/format";
import { MetricCard } from "@/components/MetricCard";
import { CashierPaymentPanel } from "@/components/RoleCoordination";
import {
  enqueueWorkflowAction,
  getQueuedWorkflowActions,
  removeQueuedWorkflowAction,
} from "@/lib/offlineOrders";

type ManagerDashboardProps = {
  tenantSlug: string;
};

type DashboardState = {
  revenue: RevenuePoint[];
  stock: StockItem[];
  staff: ActiveStaff[];
};

const emptyDashboard: DashboardState = { revenue: [], stock: [], staff: [] };
const DASHBOARD_CACHE_PREFIX = "manager-dashboard-cache";

const TABLE_ALERT_LABELS: Record<TableAlert["alert_type"], string> = {
  call_waiter: "Appeler serveur",
  request_bill: "Addition",
  request_charger_ios: "Chargeur iPhone",
  request_charger_android: "Chargeur Android",
};

const INSIGHT_LABELS: Record<AiGrowthInsight["insight_type"], string> = {
  dynamic_pricing_event: "Forfait Rush",
  inventory_liquidation: "Liquidation intelligente",
  smart_upsell: "Upsell prédictif",
};

function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}

function readCachedDashboard(tenantSlug: string): DashboardState | null {
  try {
    const cached = window.localStorage.getItem(`${DASHBOARD_CACHE_PREFIX}:${tenantSlug}`);
    return cached ? (JSON.parse(cached) as DashboardState) : null;
  } catch {
    return null;
  }
}

function writeCachedDashboard(tenantSlug: string, dashboard: DashboardState): void {
  window.localStorage.setItem(`${DASHBOARD_CACHE_PREFIX}:${tenantSlug}`, JSON.stringify(dashboard));
}

function playAssistancePing() {
  const AudioContextClass =
    window.AudioContext ||
    (window as Window & typeof globalThis & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!AudioContextClass) {
    return;
  }
  const context = new AudioContextClass();
  const oscillator = context.createOscillator();
  const gain = context.createGain();
  oscillator.type = "sine";
  oscillator.frequency.value = 1046;
  gain.gain.value = 0.045;
  oscillator.connect(gain);
  gain.connect(context.destination);
  oscillator.addEventListener("ended", () => void context.close(), { once: true });
  oscillator.start();
  oscillator.stop(context.currentTime + 0.14);
}

function tableAlertIcon(alertType: TableAlert["alert_type"]) {
  if (alertType === "request_bill") {
    return <ReceiptText aria-hidden="true" size={16} />;
  }
  if (alertType === "request_charger_ios" || alertType === "request_charger_android") {
    return <Smartphone aria-hidden="true" size={16} />;
  }
  return <Bell aria-hidden="true" size={16} />;
}

type MenuEditorDraft = MenuItemMutation;

const emptyMenuDraft = (categoryId: string): MenuEditorDraft => ({
  category_id: categoryId,
  name: "",
  description: null,
  price: "0.000",
  vat_rate: "0.0700",
  stock_quantity: 0,
  low_stock_threshold: 5,
  is_available: true,
});

function itemToDraft(item: ManagedMenuItem): MenuEditorDraft {
  return {
    category_id: item.category_id,
    name: item.name,
    description: item.description,
    price: item.price,
    vat_rate: item.vat_rate,
    stock_quantity: item.stock_quantity,
    low_stock_threshold: item.low_stock_threshold,
    sort_order: item.sort_order,
    is_available: item.is_available,
  };
}

type MenuStructurePanelProps = {
  tenantSlug: string;
  token: string;
  onError: (message: string | null) => void;
  onMessage: (message: string | null) => void;
};

function MenuStructurePanel({ tenantSlug, token, onError, onMessage }: MenuStructurePanelProps) {
  const [config, setConfig] = useState<MenuConfig | null>(null);
  const [categoryName, setCategoryName] = useState("");
  const [editorDraft, setEditorDraft] = useState<MenuEditorDraft | null>(null);
  const [editingItemId, setEditingItemId] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);

  const loadMenu = useCallback(async () => {
    try {
      setConfig(await fetchManagerMenuConfig({ tenantSlug, token }));
    } catch (loadError) {
      onError(isApiError(loadError) ? loadError.message : "Chargement du menu impossible.");
    }
  }, [onError, tenantSlug, token]);

  useEffect(() => {
    const loadTimer = window.setTimeout(() => void loadMenu(), 0);
    return () => window.clearTimeout(loadTimer);
  }, [loadMenu]);

  async function handleCreateCategory(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const normalizedName = categoryName.trim();
    if (!normalizedName) {
      return;
    }
    setBusyId("new-category");
    onError(null);
    try {
      const category = await createManagerMenuCategory({ tenantSlug, token, name: normalizedName });
      setConfig((current) =>
        current
          ? {
              ...current,
              menu_version: current.menu_version + 1,
              categories: [...current.categories, category].sort(
                (first, second) => first.sort_order - second.sort_order,
              ),
            }
          : current,
      );
      setCategoryName("");
      onMessage(`Catégorie « ${category.name} » ajoutée.`);
    } catch (createError) {
      onError(isApiError(createError) ? createError.message : "Création de la catégorie impossible.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleDeleteCategory(categoryId: string) {
    if (!config) {
      return;
    }
    const category = config.categories.find((entry) => entry.id === categoryId);
    if (!category || !window.confirm(`Supprimer la catégorie « ${category.name} » ?`)) {
      return;
    }
    setBusyId(categoryId);
    onError(null);
    try {
      await deleteManagerMenuCategory({ tenantSlug, token, categoryId });
      setConfig((current) =>
        current
          ? {
              ...current,
              menu_version: current.menu_version + 1,
              categories: current.categories.filter((entry) => entry.id !== categoryId),
            }
          : current,
      );
      onMessage("Catégorie supprimée.");
    } catch (deleteError) {
      onError(isApiError(deleteError) ? deleteError.message : "Suppression de la catégorie impossible.");
    } finally {
      setBusyId(null);
    }
  }

  async function moveCategory(categoryId: string, direction: -1 | 1) {
    if (!config) {
      return;
    }
    const ordered = [...config.categories].sort((first, second) => first.sort_order - second.sort_order);
    const currentIndex = ordered.findIndex((category) => category.id === categoryId);
    const targetIndex = currentIndex + direction;
    if (currentIndex < 0 || targetIndex < 0 || targetIndex >= ordered.length) {
      return;
    }
    const current = ordered[currentIndex];
    const target = ordered[targetIndex];
    setBusyId(categoryId);
    try {
      const [updatedCurrent, updatedTarget] = await Promise.all([
        updateManagerMenuCategory({
          tenantSlug,
          token,
          categoryId: current.id,
          changes: { sort_order: target.sort_order },
        }),
        updateManagerMenuCategory({
          tenantSlug,
          token,
          categoryId: target.id,
          changes: { sort_order: current.sort_order },
        }),
      ]);
      setConfig((snapshot) =>
        snapshot
          ? {
              ...snapshot,
              menu_version: snapshot.menu_version + 2,
              categories: snapshot.categories
                .map((category) => {
                  if (category.id === updatedCurrent.id) return updatedCurrent;
                  if (category.id === updatedTarget.id) return updatedTarget;
                  return category;
                })
                .sort((first, second) => first.sort_order - second.sort_order),
            }
          : snapshot,
      );
    } catch (moveError) {
      onError(isApiError(moveError) ? moveError.message : "Réorganisation impossible.");
      await loadMenu();
    } finally {
      setBusyId(null);
    }
  }

  function openNewItem(categoryId: string) {
    setEditingItemId(null);
    setEditorDraft(emptyMenuDraft(categoryId));
  }

  function openItem(item: ManagedMenuItem) {
    setEditingItemId(item.id);
    setEditorDraft(itemToDraft(item));
  }

  async function handleSaveItem(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editorDraft || !config) {
      return;
    }
    setIsSaving(true);
    onError(null);
    try {
      const savedItem = editingItemId
        ? await updateManagerMenuItem({
            tenantSlug,
            token,
            itemId: editingItemId,
            changes: editorDraft,
          })
        : await createManagerMenuItem({ tenantSlug, token, item: editorDraft });
      setConfig((current) => {
        if (!current) return current;
        const items = editingItemId
          ? current.items.map((item) => (item.id === savedItem.id ? savedItem : item))
          : [...current.items, savedItem];
        return { ...current, menu_version: current.menu_version + 1, items };
      });
      setEditorDraft(null);
      setEditingItemId(null);
      onMessage(editingItemId ? "Article mis à jour sur les menus QR." : "Article publié sur les menus QR.");
    } catch (saveError) {
      onError(isApiError(saveError) ? saveError.message : "Enregistrement de l'article impossible.");
    } finally {
      setIsSaving(false);
    }
  }

  async function handleDeleteItem(item: ManagedMenuItem) {
    if (!window.confirm(`Retirer « ${item.name} » du menu ?`)) {
      return;
    }
    setBusyId(item.id);
    onError(null);
    try {
      await deleteManagerMenuItem({ tenantSlug, token, itemId: item.id });
      setConfig((current) =>
        current
          ? {
              ...current,
              menu_version: current.menu_version + 1,
              items: current.items.filter((entry) => entry.id !== item.id),
            }
          : current,
      );
      onMessage("Article retiré sans altérer l'historique des commandes.");
    } catch (deleteError) {
      onError(isApiError(deleteError) ? deleteError.message : "Suppression de l'article impossible.");
    } finally {
      setBusyId(null);
    }
  }

  if (!config) {
    return <section className="menu-structure-panel"><p className="empty-state">Chargement de la structure du menu…</p></section>;
  }

  return (
    <section className="menu-structure-panel" aria-labelledby="menu-structure-title">
      <header className="menu-structure-header">
        <div>
          <p className="eyebrow">Version en direct {config.menu_version}</p>
          <h2 id="menu-structure-title">Structure du Menu</h2>
          <p>{config.preferences.business_name} · prix en TND à trois décimales</p>
        </div>
        <form className="category-create-form" onSubmit={handleCreateCategory}>
          <label htmlFor="new-menu-category">Nouvelle catégorie</label>
          <div>
            <input id="new-menu-category" maxLength={120} onChange={(event) => setCategoryName(event.target.value)} placeholder="Spécial Ramadan" value={categoryName} />
            <button disabled={busyId === "new-category" || !categoryName.trim()} title="Ajouter la catégorie" type="submit"><Plus aria-hidden="true" size={18} /></button>
          </div>
        </form>
      </header>

      <div className="category-tree">
        {config.categories.map((category, categoryIndex) => {
          const categoryItems = config.items
            .filter((item) => item.category_id === category.id)
            .sort((first, second) => first.sort_order - second.sort_order);
          return (
            <section className="category-branch" key={category.id}>
              <header>
                <div>
                  <span>{String(categoryIndex + 1).padStart(2, "0")}</span>
                  <div><h3>{category.name}</h3><p>{categoryItems.length} article(s)</p></div>
                </div>
                <div className="category-actions">
                  <button aria-label={`Monter ${category.name}`} disabled={categoryIndex === 0 || busyId === category.id} onClick={() => void moveCategory(category.id, -1)} title="Monter" type="button"><ArrowUp aria-hidden="true" size={16} /></button>
                  <button aria-label={`Descendre ${category.name}`} disabled={categoryIndex === config.categories.length - 1 || busyId === category.id} onClick={() => void moveCategory(category.id, 1)} title="Descendre" type="button"><ArrowDown aria-hidden="true" size={16} /></button>
                  <button className="add-item-button" onClick={() => openNewItem(category.id)} type="button"><Plus aria-hidden="true" size={16} /> Ajouter un Article</button>
                  <button aria-label={`Supprimer ${category.name}`} className="danger-icon-button" disabled={categoryItems.length > 0 || busyId === category.id} onClick={() => void handleDeleteCategory(category.id)} title={categoryItems.length ? "Videz la catégorie avant de la supprimer" : "Supprimer la catégorie"} type="button"><Trash2 aria-hidden="true" size={16} /></button>
                </div>
              </header>
              <div className="category-items">
                {categoryItems.map((item) => (
                  <article className="menu-editor-row" key={item.id}>
                    <button className="menu-editor-main" onClick={() => openItem(item)} type="button">
                      <span className={item.is_available ? "availability-dot" : "availability-dot availability-dot--off"} />
                      <div><strong>{item.name}</strong><span>TVA {(Number(item.vat_rate) * 100).toFixed(0)} % · seuil {item.low_stock_threshold}</span></div>
                      <p className={item.stock_quantity <= item.low_stock_threshold ? "menu-stock menu-stock--low" : "menu-stock"}>{item.stock_quantity} en stock</p>
                      <strong>{formatTnd(item.price)}</strong>
                      <Pencil aria-hidden="true" size={16} />
                    </button>
                    <button aria-label={`Supprimer ${item.name}`} className="row-delete-button" disabled={busyId === item.id} onClick={() => void handleDeleteItem(item)} title="Retirer l'article" type="button"><Trash2 aria-hidden="true" size={16} /></button>
                  </article>
                ))}
                {!categoryItems.length ? <p className="category-empty">Aucun article dans cette catégorie.</p> : null}
              </div>
            </section>
          );
        })}
      </div>

      {editorDraft ? (
        <div className="menu-editor-backdrop" role="presentation">
          <form className="menu-item-editor" onSubmit={handleSaveItem}>
            <header><div><p className="eyebrow">Édition en direct</p><h2>{editingItemId ? "Modifier l'article" : "Nouvel article"}</h2></div><button aria-label="Fermer" onClick={() => setEditorDraft(null)} title="Fermer" type="button"><X aria-hidden="true" size={19} /></button></header>
            <div className="menu-editor-fields">
              <label>Nom<input maxLength={160} onChange={(event) => setEditorDraft((current) => current ? { ...current, name: event.target.value } : current)} required value={editorDraft.name} /></label>
              <label>Catégorie<select onChange={(event) => setEditorDraft((current) => current ? { ...current, category_id: event.target.value } : current)} value={editorDraft.category_id}>{config.categories.map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}</select></label>
              <label className="field-wide">Description<textarea maxLength={700} onChange={(event) => setEditorDraft((current) => current ? { ...current, description: event.target.value || null } : current)} rows={3} value={editorDraft.description ?? ""} /></label>
              <label>Prix HT (TND)<input inputMode="decimal" min="0" onChange={(event) => setEditorDraft((current) => current ? { ...current, price: event.target.value } : current)} required step="0.001" type="number" value={editorDraft.price} /></label>
              <label>Classe TVA<select onChange={(event) => setEditorDraft((current) => current ? { ...current, vat_rate: event.target.value } : current)} value={editorDraft.vat_rate}><option value="0.0000">0 %</option><option value="0.0700">7 %</option><option value="0.1300">13 %</option><option value="0.1900">19 %</option></select></label>
              <label>Stock initial<input min="0" onChange={(event) => setEditorDraft((current) => current ? { ...current, stock_quantity: Number(event.target.value) } : current)} required type="number" value={editorDraft.stock_quantity} /></label>
              <label>Seuil stock faible<input min="0" onChange={(event) => setEditorDraft((current) => current ? { ...current, low_stock_threshold: Number(event.target.value) } : current)} required type="number" value={editorDraft.low_stock_threshold} /></label>
            </div>
            <label className="stockout-switch"><input checked={!editorDraft.is_available} onChange={(event) => setEditorDraft((current) => current ? { ...current, is_available: !event.target.checked } : current)} type="checkbox" /><span aria-hidden="true" /><div><strong>En rupture de stock</strong><small>Masque immédiatement l&apos;article sur tous les QR.</small></div></label>
            <footer><button className="secondary-editor-button" onClick={() => setEditorDraft(null)} type="button">Annuler</button><button className="save-item-button" disabled={isSaving} type="submit"><Save aria-hidden="true" size={18} />{isSaving ? "Enregistrement" : "Enregistrer et publier"}</button></footer>
          </form>
        </div>
      ) : null}
    </section>
  );
}

export function ManagerDashboard({ tenantSlug }: ManagerDashboardProps) {
  const [activeTab, setActiveTab] = useState<"overview" | "menu">("overview");
  const [token, setToken] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [dashboard, setDashboard] = useState<DashboardState>(emptyDashboard);
  const [insights, setInsights] = useState<AiGrowthInsight[]>([]);
  const [shiftSnapshot, setShiftSnapshot] = useState<ActiveShiftSnapshot | null>(null);
  const [closingCashActual, setClosingCashActual] = useState("");
  const [tableAlerts, setTableAlerts] = useState<TableAlert[]>([]);
  const [checkoutOrders, setCheckoutOrders] = useState<WorkflowOrder[]>([]);
  const [payingOrderId, setPayingOrderId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [lockedFeatures, setLockedFeatures] = useState<string[]>([]);
  const [isOnline, setIsOnline] = useState(true);
  const [isLoading, setIsLoading] = useState(false);
  const [applyingInsightId, setApplyingInsightId] = useState<string | null>(null);
  const [resolvingAlertId, setResolvingAlertId] = useState<string | null>(null);
  const [isClosingShift, setIsClosingShift] = useState(false);
  const dashboardRef = useRef<DashboardState>(emptyDashboard);
  const knownAlertIds = useRef<Set<string>>(new Set());

  const syncQueuedPayments = useCallback(async () => {
    if (!token || !navigator.onLine) return;
    const queued = await getQueuedWorkflowActions(tenantSlug);
    for (const action of queued.filter((candidate) => candidate.action === "payment")) {
      try {
        await payWorkflowOrder({
          tenantSlug,
          token,
          orderId: action.orderId,
          amountTtc: String(action.payload.amountTtc),
          receivedAmount: String(action.payload.receivedAmount),
          paymentMethod: action.payload.paymentMethod as "cash" | "digital",
          selectedOrderItemIds: action.payload.selectedOrderItemIds as string[],
          expectedStateVersion: Number(action.payload.expectedStateVersion),
        });
        await removeQueuedWorkflowAction(tenantSlug, action.id);
      } catch (syncError) {
        if (syncError instanceof TypeError) return;
        if (syncError instanceof ApiError && [404, 409, 422].includes(syncError.status)) {
          await removeQueuedWorkflowAction(tenantSlug, action.id);
          continue;
        }
        return;
      }
    }
  }, [tenantSlug, token]);

  useEffect(() => {
    const setupTimer = window.setTimeout(() => {
      setToken(window.localStorage.getItem(`manager-token:${tenantSlug}`));
      setIsOnline(navigator.onLine);
      const cachedDashboard = readCachedDashboard(tenantSlug);
      if (cachedDashboard) {
        dashboardRef.current = cachedDashboard;
        setDashboard(cachedDashboard);
      }
    }, 0);
    return () => window.clearTimeout(setupTimer);
  }, [tenantSlug]);

  useEffect(() => {
    dashboardRef.current = dashboard;
  }, [dashboard]);

  const loadDashboard = useCallback(async () => {
    if (!token) {
      return;
    }
    setIsLoading(true);
    setError(null);

    const [revenueResult, stockResult, staffResult, insightResult, shiftResult, checkoutResult] =
      await Promise.allSettled([
        managerFetch<RevenuePoint[]>(tenantSlug, token, "/metrics/revenue?period=daily"),
        managerFetch<StockItem[]>(tenantSlug, token, "/stock/live"),
        managerFetch<ActiveStaff[]>(tenantSlug, token, "/workers/active"),
        managerFetch<AiGrowthInsight[]>(tenantSlug, token, "/api/insights/active"),
        managerFetch<ActiveShiftSnapshot>(tenantSlug, token, "/shifts/active"),
        fetchCheckoutQueue({ tenantSlug, token }),
      ]);

    const nextLockedFeatures: string[] = [];
    const tierResults: Array<[PromiseSettledResult<unknown>, string]> = [
      [revenueResult, "Revenue metrics"],
      [stockResult, "Stock management"],
      [staffResult, "Worker clock-in"],
      [insightResult, "AI El-Boss"],
      [shiftResult, "Shift Hub"],
      [checkoutResult, "Cashier Hub"],
    ];
    for (const [result, label] of tierResults) {
      if (result.status === "rejected" && isApiError(result.reason) && result.reason.status === 402) {
        nextLockedFeatures.push(label);
      }
    }

    const currentDashboard = dashboardRef.current;
    const nextDashboard: DashboardState = {
      revenue: revenueResult.status === "fulfilled" ? revenueResult.value : currentDashboard.revenue,
      stock: stockResult.status === "fulfilled" ? stockResult.value : currentDashboard.stock,
      staff: staffResult.status === "fulfilled" ? staffResult.value : currentDashboard.staff,
    };
    dashboardRef.current = nextDashboard;
    setDashboard(nextDashboard);
    if (revenueResult.status === "fulfilled" || stockResult.status === "fulfilled" || staffResult.status === "fulfilled") {
      writeCachedDashboard(tenantSlug, nextDashboard);
    }

    if (insightResult.status === "fulfilled") {
      setInsights(insightResult.value);
    }
    if (shiftResult.status === "fulfilled") {
      setShiftSnapshot(shiftResult.value);
    } else if (isApiError(shiftResult.reason) && shiftResult.reason.status === 404) {
      setShiftSnapshot(null);
    }
    if (checkoutResult.status === "fulfilled") {
      setCheckoutOrders(checkoutResult.value);
    }

    const failedRequest = [revenueResult, stockResult, staffResult, insightResult, shiftResult, checkoutResult].find(
      (result) =>
        result.status === "rejected" &&
        (!isApiError(result.reason) || ![402, 404].includes(result.reason.status)),
    );
    if (failedRequest?.status === "rejected") {
      setError(
        isApiError(failedRequest.reason)
          ? failedRequest.reason.message
          : "Réseau indisponible. Dernier instantané sécurisé affiché.",
      );
    }

    setLockedFeatures(nextLockedFeatures);
    setIsOnline(navigator.onLine);
    setIsLoading(false);
  }, [tenantSlug, token]);

  useEffect(() => {
    const loadTimer = window.setTimeout(() => void loadDashboard(), 0);
    return () => window.clearTimeout(loadTimer);
  }, [loadDashboard]);

  useEffect(() => {
    const syncTimer = window.setInterval(() => void syncQueuedPayments(), 4000);
    const initialTimer = window.setTimeout(() => void syncQueuedPayments(), 0);
    return () => {
      window.clearInterval(syncTimer);
      window.clearTimeout(initialTimer);
    };
  }, [syncQueuedPayments]);

  useEffect(() => {
    if (!token) {
      return;
    }
    const source = new EventSource(buildManagerAlertStreamUrl(tenantSlug, token));
    source.addEventListener("tenant-alerts", (event) => {
      try {
        const payload = JSON.parse(event.data) as AlertStreamPayload;
        const incomingIds = new Set(payload.table_alerts.map((alert) => alert.id));
        const hasNewAlert = payload.table_alerts.some((alert) => !knownAlertIds.current.has(alert.id));
        knownAlertIds.current = incomingIds;
        setTableAlerts(payload.table_alerts);
        if (hasNewAlert) {
          playAssistancePing();
        }
      } catch {
        setError("Le flux d'assistance a envoyé une donnée illisible.");
      }
    });
    source.addEventListener("error", () => {
      setError("Flux d'assistance déconnecté. Reconnexion automatique.");
    });
    return () => source.close();
  }, [tenantSlug, token]);

  useEffect(() => {
    function handleOnline() {
      setIsOnline(true);
      void loadDashboard();
    }
    function handleOffline() {
      setIsOnline(false);
      setError("Réseau indisponible. Dernier instantané sécurisé affiché.");
    }
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, [loadDashboard]);

  async function handleLogin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setIsLoading(true);
    setError(null);
    try {
      const response = await loginManager({ tenantSlug, email, password });
      window.localStorage.setItem(`manager-token:${tenantSlug}`, response.access_token);
      setToken(response.access_token);
      setPassword("");
    } catch (loginError) {
      setError(isApiError(loginError) ? loginError.message : "Connexion impossible.");
    } finally {
      setIsLoading(false);
    }
  }

  function handleLogout() {
    window.localStorage.removeItem(`manager-token:${tenantSlug}`);
    setToken(null);
    setDashboard(emptyDashboard);
    setInsights([]);
    setShiftSnapshot(null);
    setTableAlerts([]);
    setCheckoutOrders([]);
  }

  async function handleApplyInsight(insightId: string) {
    if (!token) {
      return;
    }
    setApplyingInsightId(insightId);
    setError(null);
    try {
      await applyGrowthInsight({ tenantSlug, token, insightId });
      setInsights((current) => current.filter((insight) => insight.id !== insightId));
      setActionMessage("Action AI appliquée aux opérations en direct.");
      await loadDashboard();
    } catch (applyError) {
      setError(isApiError(applyError) ? applyError.message : "Application de l'action impossible.");
    } finally {
      setApplyingInsightId(null);
    }
  }

  async function handleResolveAlert(alertId: string) {
    if (!token) {
      return;
    }
    setResolvingAlertId(alertId);
    try {
      await resolveTableAlert({ tenantSlug, token, alertId });
      setTableAlerts((current) => current.filter((alert) => alert.id !== alertId));
      knownAlertIds.current.delete(alertId);
    } catch (resolveError) {
      setError(isApiError(resolveError) ? resolveError.message : "Résolution impossible.");
    } finally {
      setResolvingAlertId(null);
    }
  }

  async function handleCloseShift() {
    if (!token || !shiftSnapshot || !closingCashActual) {
      return;
    }
    setIsClosingShift(true);
    setError(null);
    try {
      const report = await closeCashShift({ tenantSlug, token, closingCashActual });
      setShiftSnapshot(null);
      setClosingCashActual("");
      setActionMessage(`Z-Report verrouillé · écart ${formatTnd(report.discrepancy)}`);
    } catch (closeError) {
      setError(isApiError(closeError) ? closeError.message : "Clôture du shift impossible.");
    } finally {
      setIsClosingShift(false);
    }
  }

  async function handleWorkflowPayment(input: {
    order: WorkflowOrder;
    amountTtc: string;
    receivedAmount: string;
    paymentMethod: "cash" | "digital";
    selectedOrderItemIds: string[];
  }) {
    if (!token) return;
    setPayingOrderId(input.order.id);
    setError(null);
    try {
      const payment = await payWorkflowOrder({
        tenantSlug,
        token,
        orderId: input.order.id,
        amountTtc: input.amountTtc,
        receivedAmount: input.receivedAmount,
        paymentMethod: input.paymentMethod,
        selectedOrderItemIds: input.selectedOrderItemIds,
        expectedStateVersion: input.order.state_version,
      });
      setCheckoutOrders((current) =>
        payment.order.lifecycle_status === "completed"
          ? current.filter((order) => order.id !== payment.order.id)
          : current.map((order) => (order.id === payment.order.id ? payment.order : order)),
      );
      setActionMessage(`Paiement enregistré · monnaie ${formatTnd(payment.change_due)}`);
    } catch (paymentError) {
      if (paymentError instanceof TypeError) {
        await enqueueWorkflowAction({
          tenantSlug,
          orderId: input.order.id,
          action: "payment",
          payload: {
            amountTtc: input.amountTtc,
            receivedAmount: input.receivedAmount,
            paymentMethod: input.paymentMethod,
            selectedOrderItemIds: input.selectedOrderItemIds,
            expectedStateVersion: input.order.state_version,
          },
        });
        setActionMessage("Hors-ligne : paiement sécurisé localement, synchronisation automatique.");
      } else {
        setError(isApiError(paymentError) ? paymentError.message : "Encaissement impossible.");
        await loadDashboard();
      }
    } finally {
      setPayingOrderId(null);
    }
  }

  if (!token) {
    return (
      <main className="dashboard-shell dashboard-shell--login">
        <section className="login-panel">
          <ShieldCheck aria-hidden="true" size={28} />
          <h1>Espace Manager</h1>
          <form onSubmit={handleLogin} className="login-form">
            <label>
              Email
              <input autoComplete="email" onChange={(event) => setEmail(event.target.value)} required type="email" value={email} />
            </label>
            <label>
              Mot de passe
              <input autoComplete="current-password" onChange={(event) => setPassword(event.target.value)} required type="password" value={password} />
            </label>
            {error ? <p className="form-error">{error}</p> : null}
            <button className="primary-button" disabled={isLoading} type="submit">
              {isLoading ? "Connexion" : "Se connecter"}
            </button>
          </form>
        </section>
      </main>
    );
  }

  const totalRevenue = dashboard.revenue.reduce((sum, point) => sum + Number(point.revenue), 0);
  const lowStockItems = dashboard.stock.filter((item) => item.stock_quantity <= 5);
  const maxRevenue = Math.max(...dashboard.revenue.map((point) => Number(point.revenue)), 1);
  const estimatedGain = insights.reduce((sum, insight) => sum + Number(insight.potential_revenue_gain), 0);
  const actualCash = Number(closingCashActual);
  const currentDrift =
    shiftSnapshot && closingCashActual && Number.isFinite(actualCash)
      ? actualCash - Number(shiftSnapshot.expected_closing_cash)
      : null;

  return (
    <main className="dashboard-shell">
      <header className="dashboard-header">
        <div>
          <p className="eyebrow">{tenantSlug}</p>
          <h1>Centre de Commande</h1>
        </div>
        <nav className="dashboard-actions" aria-label="Actions du tableau de bord">
          <button className="icon-button" onClick={() => void loadDashboard()} title="Actualiser" type="button">
            <RefreshCw aria-hidden="true" size={18} />
          </button>
          <button className="icon-button" onClick={handleLogout} title="Déconnexion" type="button">
            <LogOut aria-hidden="true" size={18} />
          </button>
        </nav>
      </header>

      {error ? <p className="banner banner--error">{error}</p> : null}
      {actionMessage ? <p className="banner banner--success">{actionMessage}</p> : null}
      {!isOnline ? <p className="banner banner--locked">Hors-ligne : instantané local sécurisé.</p> : null}
      {lockedFeatures.length ? <p className="banner banner--locked">{lockedFeatures.join(", ")} indisponible(s) sur ce forfait.</p> : null}

      <nav className="manager-tabs" aria-label="Sections du centre de commande">
        <button aria-selected={activeTab === "overview"} className={activeTab === "overview" ? "manager-tab manager-tab--active" : "manager-tab"} onClick={() => setActiveTab("overview")} role="tab" type="button"><BarChart3 aria-hidden="true" size={17} /> Vue exécutive</button>
        <button aria-selected={activeTab === "menu"} className={activeTab === "menu" ? "manager-tab manager-tab--active" : "manager-tab"} onClick={() => setActiveTab("menu")} role="tab" type="button"><Utensils aria-hidden="true" size={17} /> Structure du Menu</button>
      </nav>

      {activeTab === "menu" ? (
        <MenuStructurePanel
          onError={setError}
          onMessage={setActionMessage}
          tenantSlug={tenantSlug}
          token={token}
        />
      ) : (
        <>
      <section className="ai-copilot-panel" aria-labelledby="ai-copilot-title">
        <header>
          <div>
            <span className="ai-copilot-icon"><BrainCircuit aria-hidden="true" size={22} /></span>
            <div>
              <p>Co-pilote rendement</p>
              <h2 id="ai-copilot-title">AI El-Boss Co-Pilote</h2>
            </div>
          </div>
          <strong><TrendingUp aria-hidden="true" size={18} /> +{formatTnd(estimatedGain)}</strong>
        </header>
        <div className="ai-insight-list">
          {insights.map((insight) => (
            <article className="ai-insight-row" key={insight.id}>
              <div>
                <span>{INSIGHT_LABELS[insight.insight_type]}</span>
                <h3>{insight.recommended_action}</h3>
                <p>Gain journalier estimé <strong>+{formatTnd(insight.potential_revenue_gain)}</strong></p>
              </div>
              <button disabled={applyingInsightId === insight.id} onClick={() => void handleApplyInsight(insight.id)} type="button">
                <Sparkles aria-hidden="true" size={17} />
                {applyingInsightId === insight.id ? "Application" : "Appliquer"}
              </button>
            </article>
          ))}
          {!insights.length ? <p className="ai-empty"><Check aria-hidden="true" size={17} /> Les recommandations du jour sont appliquées.</p> : null}
        </div>
      </section>

      <div className="metric-grid">
        <MetricCard icon={BarChart3} label="Chiffre d'affaires" tone="green" value={formatTnd(totalRevenue)} />
        <MetricCard icon={Warehouse} label="Stock critique" tone="red" value={String(lowStockItems.length)} />
        <MetricCard icon={Users} label="Équipe présente" tone="blue" value={String(dashboard.staff.length)} />
      </div>

      <div className="dashboard-ops-layout">
        <div className="dashboard-main-content">
          <section className="shift-hub">
            <div className="panel-heading">
              <div>
                <p className="eyebrow">Session comptable</p>
                <h2>Shift Hub & Z-Report</h2>
              </div>
              <WalletCards aria-hidden="true" size={21} />
            </div>
            {shiftSnapshot ? (
              <>
                <div className="shift-metrics">
                  <div><span>Caissier actif</span><strong>{shiftSnapshot.shift.user_id.slice(0, 8)}</strong></div>
                  <div><span>Fond attendu</span><strong>{formatTnd(shiftSnapshot.expected_closing_cash)}</strong></div>
                  <div className={currentDrift && currentDrift !== 0 ? "shift-drift shift-drift--alert" : "shift-drift"}>
                    <span>Écart tiroir</span><strong>{currentDrift === null ? "Non compté" : formatTnd(currentDrift)}</strong>
                  </div>
                </div>
                <div className="shift-close-block">
                  <label>
                    Espèces réellement comptées
                    <input inputMode="decimal" min="0" onChange={(event) => setClosingCashActual(event.target.value)} placeholder="0.000" step="0.001" type="number" value={closingCashActual} />
                  </label>
                  <button disabled={isClosingShift || !closingCashActual} onClick={() => void handleCloseShift()} type="button">
                    <LockKeyhole aria-hidden="true" size={18} />
                    {isClosingShift ? "Clôture en cours" : "Clôturer le Shift (Z-Report)"}
                  </button>
                </div>
              </>
            ) : <p className="empty-state">Aucun shift de caisse actif.</p>}
          </section>

          <CashierPaymentPanel
            busyOrderId={payingOrderId}
            onPay={handleWorkflowPayment}
            orders={checkoutOrders}
          />

          <section className="panel">
            <div className="panel-heading"><h2>Tendance du revenu</h2><span>{isLoading ? "Actualisation" : "Journalier"}</span></div>
            <div className="revenue-chart" aria-label="Revenu quotidien">
              {dashboard.revenue.length ? dashboard.revenue.slice(-14).map((point) => {
                const height = Math.max(8, (Number(point.revenue) / maxRevenue) * 140);
                return <div className="revenue-bar" key={point.period_start}><span style={{ height }} /><small>{new Date(point.period_start).toLocaleDateString("fr-TN", { day: "2-digit" })}</small></div>;
              }) : <p className="empty-state">Aucune commande payée sur cette période.</p>}
            </div>
          </section>

          <div className="dashboard-columns">
            <section className="panel">
              <div className="panel-heading"><h2>Stock en direct</h2><span>{dashboard.stock.length} articles</span></div>
              <div className="stock-list">
                {dashboard.stock.map((item) => <div className="stock-row" key={item.id}><div><strong>{item.name}</strong><span>{item.is_available ? "Disponible" : "Masqué"}</span></div><p className={item.stock_quantity <= 5 ? "stock-count stock-count--low" : "stock-count"}>{item.stock_quantity <= 5 ? <AlertTriangle aria-hidden="true" size={15} /> : null}{item.stock_quantity}</p></div>)}
                {!dashboard.stock.length ? <p className="empty-state">Aucun stock.</p> : null}
              </div>
            </section>
            <section className="panel">
              <div className="panel-heading"><h2>Équipe active</h2><Clock3 aria-hidden="true" size={18} /></div>
              <div className="staff-list">
                {dashboard.staff.map((worker) => <div className="staff-row" key={worker.worker_id}><div><strong>{worker.full_name}</strong><span>{worker.assigned_role}</span></div><time dateTime={worker.clock_in_time}>{formatTime(worker.clock_in_time)}</time></div>)}
                {!dashboard.staff.length ? <p className="empty-state">Aucun membre pointé.</p> : null}
              </div>
            </section>
          </div>
        </div>

        <aside className="assistance-panel" aria-label="Demandes d'Assistance Salle">
          <div className="panel-heading"><div><p className="eyebrow">Haute priorité</p><h2>Demandes d&apos;Assistance Salle</h2></div><span>{tableAlerts.length} en attente</span></div>
          <div className="assistance-list">
            {tableAlerts.map((alert) => <article className="assistance-row" key={alert.id}><div><strong>{tableAlertIcon(alert.alert_type)} Table {alert.table_number}</strong><span>{TABLE_ALERT_LABELS[alert.alert_type]}</span></div><button disabled={resolvingAlertId === alert.id} onClick={() => void handleResolveAlert(alert.id)} type="button"><Check aria-hidden="true" size={15} /> Résolu</button></article>)}
            {!tableAlerts.length ? <p className="empty-state">Aucune demande en salle.</p> : null}
          </div>
        </aside>
      </div>
        </>
      )}
    </main>
  );
}
