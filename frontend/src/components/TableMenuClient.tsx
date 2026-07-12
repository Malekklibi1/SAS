"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Bell,
  Cable,
  Check,
  Copy,
  Minus,
  Plus,
  ReceiptText,
  Send,
  Smartphone,
  Sparkles,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";

import type {
  AlertStreamPayload,
  MenuCategory,
  MenuItem,
  ParkingAlert,
  PublicOrderInput,
  RecommendedPairing,
  TableAlertType,
  WorkflowOrder,
} from "@/lib/api";
import {
  ApiError,
  buildPublicAlertStreamUrl,
  createPublicOrderSession,
  createTableAlert,
  fetchPublicMenu,
  placePublicOrder,
  submitWorkflowOrder,
  trackWorkflowOrder,
} from "@/lib/api";
import { formatTnd } from "@/lib/format";
import {
  createClientFingerprint,
  createClientOrderId,
  enqueueOrder,
  getQueuedOrders,
  removeQueuedOrder,
} from "@/lib/offlineOrders";
import { ClientOrderLifecycle } from "@/components/RoleCoordination";

type TableMenuClientProps = {
  tenantSlug: string;
  tableId: string;
  tableNumber: string;
  qrToken: string;
  tenantName: string;
  wifiSsid: string | null;
  wifiPassword: string | null;
  hasPowerOutlet: boolean;
  isQuietZone: boolean;
  minimumSpendAmount: string;
  promoBanner: string | null;
  recommendedPairings: RecommendedPairing[];
  categories: MenuCategory[];
  menuVersion: number;
  items: MenuItem[];
};

type Quantities = Record<string, number>;
type Instructions = Record<string, string>;

function isNetworkFailure(error: unknown): boolean {
  return error instanceof TypeError;
}

function sessionStorageKey(tenantSlug: string, tableNumber: string): string {
  return `restaurant-saas:session:${tenantSlug}:${tableNumber}`;
}

function effectivePrice(item: MenuItem): number {
  return Number(item.dynamic_price ?? item.price);
}

export function TableMenuClient({
  tenantSlug,
  tableId,
  tableNumber,
  qrToken,
  tenantName,
  wifiSsid,
  wifiPassword,
  hasPowerOutlet,
  isQuietZone,
  minimumSpendAmount,
  promoBanner,
  recommendedPairings,
  categories,
  menuVersion,
  items: initialItems,
}: TableMenuClientProps) {
  const [items, setItems] = useState(initialItems);
  const [menuCategories, setMenuCategories] = useState(categories);
  const [quantities, setQuantities] = useState<Quantities>({});
  const [instructions, setInstructions] = useState<Instructions>({});
  const [isOnline, setIsOnline] = useState(true);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [clientFingerprint, setClientFingerprint] = useState<string | null>(null);
  const [clientSessionToken, setClientSessionToken] = useState<string | null>(null);
  const [queuedCount, setQueuedCount] = useState(0);
  const [isAlertSubmitting, setIsAlertSubmitting] = useState<TableAlertType | null>(null);
  const [parkingAlert, setParkingAlert] = useState<ParkingAlert | null>(null);
  const [chargerDialogOpen, setChargerDialogOpen] = useState(false);
  const [wifiCopied, setWifiCopied] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [trackedOrder, setTrackedOrder] = useState<WorkflowOrder | null>(null);
  const copyResetTimer = useRef<number | null>(null);
  const chargerCloseButtonRef = useRef<HTMLButtonElement>(null);
  const menuVersionRef = useRef(menuVersion);

  const refreshMenu = useCallback(async () => {
    try {
      const menu = await fetchPublicMenu({ tenantSlug, tableNumber, qrToken });
      if (menu.menu_version < menuVersionRef.current) {
        return;
      }
      menuVersionRef.current = menu.menu_version;
      setItems(menu.items);
      setMenuCategories(menu.categories);
      setQuantities((current) =>
        Object.fromEntries(
          Object.entries(current).filter(([itemId]) =>
            menu.items.some((item) => item.id === itemId),
          ),
        ),
      );
    } catch {
      // Existing menu remains usable while SSE/network retries reconnect.
    }
  }, [qrToken, tableNumber, tenantSlug]);

  const selectedLines = useMemo(
    () =>
      Object.entries(quantities)
        .filter(([, quantity]) => quantity > 0)
        .map(([menuItemId, quantity]) => ({
          menu_item_id: menuItemId,
          quantity,
          ...(instructions[menuItemId]?.trim()
            ? { special_instructions: instructions[menuItemId].trim() }
            : {}),
        })),
    [instructions, quantities],
  );

  const selectedSubtotal = useMemo(
    () =>
      selectedLines.reduce((total, line) => {
        const item = items.find((candidate) => candidate.id === line.menu_item_id);
        return total + (item ? effectivePrice(item) * line.quantity : 0);
      }, 0),
    [items, selectedLines],
  );

  const upsellItems = useMemo(() => {
    const selectedIds = new Set(selectedLines.map((line) => line.menu_item_id));
    const seen = new Set<string>();
    return recommendedPairings.flatMap((pairing) => {
      if (!selectedIds.has(pairing.source_item_id) || selectedIds.has(pairing.paired_item_id)) {
        return [];
      }
      const item = items.find((candidate) => candidate.id === pairing.paired_item_id);
      if (!item || seen.has(item.id)) {
        return [];
      }
      seen.add(item.id);
      return [{ item, pairing }];
    });
  }, [items, recommendedPairings, selectedLines]);

  const minimumSpend = Number(minimumSpendAmount);
  const minimumSpendRemaining = Math.max(0, minimumSpend - selectedSubtotal);

  const syncQueuedOrders = useCallback(async () => {
    if (!navigator.onLine) {
      setIsOnline(false);
      return;
    }

    const queue = await getQueuedOrders();
    setQueuedCount(queue.length);
    for (const queuedOrder of queue) {
      try {
        await placePublicOrder(queuedOrder);
        const nextQueue = await removeQueuedOrder(queuedOrder.clientOrderId);
        setQueuedCount(nextQueue.length);
      } catch (syncError) {
        if (isNetworkFailure(syncError)) {
          setIsOnline(false);
          return;
        }
        const nextQueue = await removeQueuedOrder(queuedOrder.clientOrderId);
        setQueuedCount(nextQueue.length);
        setError(syncError instanceof ApiError ? syncError.message : "Synchronisation impossible.");
      }
    }
  }, []);

  useEffect(() => {
    let fingerprint: string | null = null;
    const setupTimer = window.setTimeout(() => {
      fingerprint = createClientFingerprint(tableNumber);
      const storedSession = window.localStorage.getItem(sessionStorageKey(tenantSlug, tableNumber));
      setClientFingerprint(fingerprint);
      setClientSessionToken(storedSession);
      setIsOnline(navigator.onLine);
      void getQueuedOrders().then((queue) => setQueuedCount(queue.length));
    }, 0);

    function handleOnline() {
      setIsOnline(true);
      void syncQueuedOrders();
    }

    function handleOffline() {
      setIsOnline(false);
    }

    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    const syncTimer = window.setInterval(() => void syncQueuedOrders(), 4000);
    const initialSyncTimer = window.setTimeout(() => void syncQueuedOrders(), 0);

    async function issueSession() {
      if (!navigator.onLine) {
        return;
      }
      if (!fingerprint) {
        fingerprint = createClientFingerprint(tableNumber);
      }
      try {
        const session = await createPublicOrderSession({
          tenantSlug,
          tableNumber,
          qrToken,
          clientFingerprint: fingerprint,
        });
        setClientSessionToken(session.session_token);
        window.localStorage.setItem(
          sessionStorageKey(tenantSlug, tableNumber),
          session.session_token,
        );
      } catch {
        setError("La session de table n'a pas pu être vérifiée.");
      }
    }

    void issueSession();

    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
      window.clearInterval(syncTimer);
      window.clearTimeout(setupTimer);
      window.clearTimeout(initialSyncTimer);
      if (copyResetTimer.current !== null) {
        window.clearTimeout(copyResetTimer.current);
      }
    };
  }, [qrToken, syncQueuedOrders, tableNumber, tenantSlug]);

  useEffect(() => {
    if (!clientSessionToken || !clientFingerprint) {
      return;
    }

    const source = new EventSource(
      buildPublicAlertStreamUrl({
        tenantSlug,
        tableId,
        clientSessionToken,
        clientFingerprint,
      }),
    );
    source.addEventListener("tenant-alerts", (event) => {
      try {
        const payload = JSON.parse(event.data) as AlertStreamPayload;
        if (payload.menu_version > menuVersionRef.current) {
          void refreshMenu();
        }
        const latestParkingAlert = payload.parking_alerts.find(
          (alert) => alert.alert_type === "chingal_approaching",
        );
        if (latestParkingAlert) {
          setParkingAlert(latestParkingAlert);
        }
      } catch {
        setError("Le flux d'alertes a envoyé une donnée illisible.");
      }
    });

    return () => source.close();
  }, [clientFingerprint, clientSessionToken, refreshMenu, tableId, tenantSlug]);

  useEffect(() => {
    function handleMenuInvalidation(event: Event) {
      const detail = (event as CustomEvent<{ tenantSlug?: string }>).detail;
      if (!detail?.tenantSlug || detail.tenantSlug === tenantSlug) {
        void refreshMenu();
      }
    }
    window.addEventListener("sas:menu-invalidated", handleMenuInvalidation);
    return () => window.removeEventListener("sas:menu-invalidated", handleMenuInvalidation);
  }, [refreshMenu, tenantSlug]);

  useEffect(() => {
    if (!trackedOrder || ["completed", "cancelled"].includes(trackedOrder.lifecycle_status)) {
      return;
    }
    const trackingTimer = window.setInterval(() => {
      void trackWorkflowOrder({
        tenantSlug,
        orderId: trackedOrder.id,
        trackingHash: trackedOrder.tracking_hash,
      }).then(setTrackedOrder).catch(() => undefined);
    }, 3000);
    return () => window.clearInterval(trackingTimer);
  }, [tenantSlug, trackedOrder]);

  useEffect(() => {
    if (!chargerDialogOpen) {
      return;
    }
    const focusFrame = window.requestAnimationFrame(() => chargerCloseButtonRef.current?.focus());
    function handleEscape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setChargerDialogOpen(false);
      }
    }
    window.addEventListener("keydown", handleEscape);
    return () => {
      window.cancelAnimationFrame(focusFrame);
      window.removeEventListener("keydown", handleEscape);
    };
  }, [chargerDialogOpen]);

  function updateQuantity(menuItemId: string, delta: number) {
    setQuantities((current) => ({
      ...current,
      [menuItemId]: Math.max(0, (current[menuItemId] ?? 0) + delta),
    }));
  }

  async function copyWifiCredentials() {
    const credentials = `Wi-Fi: ${wifiSsid ?? "Café Wi-Fi"} (MDP: ${wifiPassword ?? "Demandez le code"})`;
    try {
      await navigator.clipboard.writeText(credentials);
      setWifiCopied(true);
      if (copyResetTimer.current !== null) {
        window.clearTimeout(copyResetTimer.current);
      }
      copyResetTimer.current = window.setTimeout(() => setWifiCopied(false), 1800);
    } catch {
      setError("Impossible de copier le code Wi-Fi sur cet appareil.");
    }
  }

  async function submitOrder() {
    if (!selectedLines.length) {
      setError("Sélectionnez au moins un article.");
      return;
    }
    if (!clientSessionToken || !clientFingerprint) {
      setError("La session de table n'est pas prête.");
      return;
    }
    if (minimumSpendRemaining > 0) {
      setError(`Ajoutez encore ${formatTnd(minimumSpendRemaining)} pour cette table.`);
      return;
    }

    const order: PublicOrderInput = {
      tenantSlug,
      tableNumber,
      qrToken,
      clientSessionToken,
      clientFingerprint,
      clientOrderId: createClientOrderId(tableNumber),
      items: selectedLines,
    };

    setIsSubmitting(true);
    setError(null);
    setMessage(null);

    if (!navigator.onLine) {
      setQueuedCount((await enqueueOrder(order)).length);
      setIsSubmitting(false);
      setMessage("Commande sécurisée localement. Synchronisation au retour du réseau.");
      setQuantities({});
      setInstructions({});
      return;
    }

    try {
      const createdOrder = await submitWorkflowOrder(order);
      setTrackedOrder(createdOrder);
      setMessage(
        `Commande envoyée pour vérification manager. Total ${formatTnd(createdOrder.total_ttc)}.`,
      );
      setQuantities({});
      setInstructions({});
      await syncQueuedOrders();
    } catch (submitError) {
      if (isNetworkFailure(submitError)) {
        setQueuedCount((await enqueueOrder(order, "network_drop")).length);
        setIsOnline(false);
        setMessage("Connexion perdue. Commande sauvegardée localement pour relance.");
        setQuantities({});
        setInstructions({});
      } else {
        setError(submitError instanceof ApiError ? submitError.message : "Commande refusée.");
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  async function sendTableAlert(alertType: TableAlertType) {
    if (!clientSessionToken || !clientFingerprint) {
      setError("La session de table n'est pas prête.");
      return;
    }

    setIsAlertSubmitting(alertType);
    setError(null);
    setMessage(null);
    try {
      await createTableAlert({
        tenantSlug,
        tableId,
        alertType,
        clientSessionToken,
        clientFingerprint,
      });
      setMessage("Demande envoyée à l'équipe.");
      setChargerDialogOpen(false);
    } catch (alertError) {
      setError(alertError instanceof ApiError ? alertError.message : "Demande impossible pour le moment.");
    } finally {
      setIsAlertSubmitting(null);
    }
  }

  return (
    <main className="menu-shell">
      {parkingAlert ? (
        <aside className="parking-flash" aria-live="assertive">
          <strong>Alerte Communauté Parking</strong>
          <span>{parkingAlert.message}</span>
        </aside>
      ) : null}

      <header className="menu-header">
        <div>
          <p className="eyebrow">Menu digital</p>
          <h1>
            Bienvenue au {tenantName} <span aria-hidden="true">•</span> Table {tableNumber}
          </h1>
          <div className="table-traits" aria-label="Services de la table">
            {hasPowerOutlet ? <span>Prise disponible</span> : null}
            {isQuietZone ? <span>Zone calme</span> : null}
          </div>
        </div>
        <div className={isOnline ? "connection-pill" : "connection-pill connection-pill--offline"}>
          {isOnline ? <Wifi aria-hidden="true" size={15} /> : <WifiOff aria-hidden="true" size={15} />}
          <span>{isOnline ? "En ligne" : "Hors-ligne : Données sécurisées localement"}</span>
        </div>
      </header>

      {wifiSsid || wifiPassword ? (
        <button
          className="wifi-pill"
          onClick={() => void copyWifiCredentials()}
          type="button"
        >
          <Wifi aria-hidden="true" size={18} />
          <span>
            Wi-Fi: <strong>{wifiSsid ?? "Café Wi-Fi"}</strong> (MDP: {wifiPassword ?? "Demandez le code"})
          </span>
          {wifiCopied ? <Check aria-hidden="true" size={18} /> : <Copy aria-hidden="true" size={18} />}
        </button>
      ) : null}

      {promoBanner ? (
        <aside className="smart-promo-banner">
          <Sparkles aria-hidden="true" size={18} />
          <strong>{promoBanner}</strong>
        </aside>
      ) : null}

      {queuedCount ? (
        <p className="banner banner--locked">{queuedCount} commande locale en attente de synchronisation.</p>
      ) : null}
      {message ? <p className="banner banner--success">{message}</p> : null}
      {error ? <p className="banner banner--error">{error}</p> : null}
      {trackedOrder ? <ClientOrderLifecycle onDismiss={() => setTrackedOrder(null)} order={trackedOrder} /> : null}

      <section className="express-services" aria-label="Services Express">
        <div className="panel-heading">
          <h2>Services Express</h2>
          <span>Réponse immédiate</span>
        </div>
        <div className="express-service-grid express-service-grid--three">
          <button
            disabled={isAlertSubmitting !== null}
            onClick={() => void sendTableAlert("call_waiter")}
            type="button"
          >
            <Bell aria-hidden="true" size={19} />
            Appeler Serveur
          </button>
          <button
            disabled={isAlertSubmitting !== null}
            onClick={() => void sendTableAlert("request_bill")}
            type="button"
          >
            <ReceiptText aria-hidden="true" size={19} />
            Demander la Note
          </button>
          <button
            disabled={isAlertSubmitting !== null}
            onClick={() => setChargerDialogOpen(true)}
            type="button"
          >
            <Cable aria-hidden="true" size={19} />
            Besoin d&apos;un Chargeur
          </button>
        </div>
      </section>

      <section className="menu-list" aria-label="Articles disponibles">
        {menuCategories.map((category) => {
          const categoryItems = items.filter((item) => item.category_id === category.id);
          if (!categoryItems.length) {
            return null;
          }
          return (
            <div className="menu-category-group" key={category.id}>
              <header>
                <h2>{category.name}</h2>
                {category.description ? <p>{category.description}</p> : null}
              </header>
              {categoryItems.map((item) => {
                const quantity = quantities[item.id] ?? 0;
                return (
                  <article className="menu-item menu-item--interactive" key={item.id}>
                    <div>
                      {item.promo_label ? <span className="promo-tag">{item.promo_label}</span> : null}
                      <h2>{item.name}</h2>
                      {item.description ? <p>{item.description}</p> : null}
                      <small>{item.stock_quantity} disponible(s)</small>
                    </div>
                    <div className="menu-order-controls">
                      <div className="price-stack">
                        {item.dynamic_price ? <del>{formatTnd(item.price)}</del> : null}
                        <strong>{formatTnd(item.dynamic_price ?? item.price)}</strong>
                      </div>
                      <div className="stepper" aria-label={`Quantité ${item.name}`}>
                        <button aria-label={`Retirer ${item.name}`} disabled={quantity === 0} onClick={() => updateQuantity(item.id, -1)} type="button">
                          <Minus aria-hidden="true" size={16} />
                        </button>
                        <span>{quantity}</span>
                        <button aria-label={`Ajouter ${item.name}`} disabled={quantity >= item.stock_quantity} onClick={() => updateQuantity(item.id, 1)} type="button">
                          <Plus aria-hidden="true" size={16} />
                        </button>
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          );
        })}
      </section>

      {selectedLines.length ? (
        <aside className="cart-review-drawer" aria-label="Révision du panier">
          <div className="upsell-drawer-handle" aria-hidden="true" />
          <div className="panel-heading">
            <h2>Votre commande</h2>
            <span>{selectedLines.length} sélection(s)</span>
          </div>
          <div className="cart-notes-list">
            {selectedLines.map((line) => {
              const item = items.find((candidate) => candidate.id === line.menu_item_id);
              if (!item) {
                return null;
              }
              return (
                <label key={item.id}>
                  <span>{item.name} · {line.quantity}x</span>
                  <input
                    maxLength={500}
                    onChange={(event) =>
                      setInstructions((current) => ({ ...current, [item.id]: event.target.value }))
                    }
                    placeholder="Préférence cuisine (facultatif)"
                    value={instructions[item.id] ?? ""}
                  />
                </label>
              );
            })}
          </div>
          {upsellItems.length ? (
            <div className="ai-pairings">
              <div>
                <Sparkles aria-hidden="true" size={18} />
                <strong>AI Recommended Pairings</strong>
              </div>
              {upsellItems.map(({ item, pairing }) => (
                <button key={item.id} onClick={() => updateQuantity(item.id, 1)} type="button">
                  <span>{pairing.label}</span>
                  <strong>+ {formatTnd(item.dynamic_price ?? item.price)}</strong>
                </button>
              ))}
            </div>
          ) : null}
        </aside>
      ) : null}

      <footer className="order-bar">
        <div>
          <span>{minimumSpendRemaining > 0 ? `Encore ${formatTnd(minimumSpendRemaining)}` : "Sous-total"}</span>
          <strong>{formatTnd(selectedSubtotal)}</strong>
        </div>
        <button
          className="primary-button order-button"
          disabled={isSubmitting || !selectedLines.length || minimumSpendRemaining > 0}
          onClick={() => void submitOrder()}
          type="button"
        >
          <Send aria-hidden="true" size={17} />
          {isSubmitting ? "Envoi" : "Commander"}
        </button>
      </footer>

      {chargerDialogOpen ? (
        <div className="modal-backdrop" role="presentation">
          <section aria-labelledby="charger-title" aria-modal="true" className="charger-dialog" role="dialog">
            <header>
              <div>
                <p className="eyebrow">Service Express</p>
                <h2 id="charger-title">Quel câble vous faut-il ?</h2>
              </div>
              <button ref={chargerCloseButtonRef} aria-label="Fermer" onClick={() => setChargerDialogOpen(false)} type="button">
                <X aria-hidden="true" size={20} />
              </button>
            </header>
            <div>
              <button onClick={() => void sendTableAlert("request_charger_ios")} type="button">
                <Cable aria-hidden="true" size={24} />
                iPhone / Lightning
              </button>
              <button onClick={() => void sendTableAlert("request_charger_android")} type="button">
                <Smartphone aria-hidden="true" size={24} />
                USB Type-C
              </button>
            </div>
          </section>
        </div>
      ) : null}
    </main>
  );
}
