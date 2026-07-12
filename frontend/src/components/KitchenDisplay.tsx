"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Bell, Clock3, PackageCheck, PlugZap, Volume2, WifiOff } from "lucide-react";

import {
  ApiError,
  buildKitchenStreamUrl,
  markKitchenOrderReady,
  type KitchenOrderEvent,
  type KitchenStreamPayload,
} from "@/lib/api";
import {
  enqueueKitchenReady,
  getQueuedKitchenActions,
  readKitchenSnapshot,
  removeQueuedKitchenAction,
  saveKitchenSnapshot,
} from "@/lib/offlineOrders";

type KitchenDisplayProps = {
  tenantSlug: string;
};

const LANE_LABELS = {
  red: "Urgent · +20 min",
  amber: "À surveiller · 12–20 min",
  green: "Dans les temps · -12 min",
} as const;

function formatElapsed(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  const remainingSeconds = seconds % 60;
  return `${minutes}:${String(remainingSeconds).padStart(2, "0")}`;
}

function playBeep() {
  const AudioContextClass =
    window.AudioContext ||
    (window as Window & typeof globalThis & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!AudioContextClass) {
    return;
  }
  const context = new AudioContextClass();
  const oscillator = context.createOscillator();
  const gain = context.createGain();
  oscillator.type = "square";
  oscillator.frequency.value = 880;
  gain.gain.value = 0.035;
  oscillator.connect(gain);
  gain.connect(context.destination);
  oscillator.addEventListener("ended", () => void context.close(), { once: true });
  oscillator.start();
  oscillator.stop(context.currentTime + 0.16);
}

function urgencyForSeconds(seconds: number): KitchenOrderEvent["urgency"] {
  if (seconds > 20 * 60) {
    return "red";
  }
  if (seconds > 12 * 60) {
    return "amber";
  }
  return "green";
}

export function KitchenDisplay({ tenantSlug }: KitchenDisplayProps) {
  const [orders, setOrders] = useState<KitchenOrderEvent[]>([]);
  const [managerToken, setManagerToken] = useState<string | null>(null);
  const [connectionState, setConnectionState] = useState<"connecting" | "live" | "offline">("connecting");
  const [audioArmed, setAudioArmed] = useState(false);
  const [readyOrderId, setReadyOrderId] = useState<string | null>(null);
  const [queuedActionCount, setQueuedActionCount] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const knownOrderIds = useRef<Set<string>>(new Set());
  const audioArmedRef = useRef(false);

  const syncKitchenActions = useCallback(async () => {
    if (!managerToken || !navigator.onLine) {
      return;
    }
    const actions = await getQueuedKitchenActions(tenantSlug);
    setQueuedActionCount(actions.length);
    for (const action of actions) {
      try {
        await markKitchenOrderReady({ tenantSlug, token: managerToken, orderId: action.orderId });
        const remaining = await removeQueuedKitchenAction(tenantSlug, action.id);
        setQueuedActionCount(remaining.length);
      } catch (syncError) {
        if (syncError instanceof TypeError) {
          setConnectionState("offline");
          return;
        }
        if (syncError instanceof ApiError && [404, 409].includes(syncError.status)) {
          const remaining = await removeQueuedKitchenAction(tenantSlug, action.id);
          setQueuedActionCount(remaining.length);
          continue;
        }
        setError(syncError instanceof ApiError ? syncError.message : "Synchronisation cuisine impossible.");
        return;
      }
    }
  }, [managerToken, tenantSlug]);

  useEffect(() => {
    const setupTimer = window.setTimeout(() => {
      setManagerToken(window.localStorage.getItem(`manager-token:${tenantSlug}`));
      void readKitchenSnapshot(tenantSlug).then((snapshot) => {
        if (snapshot) {
          setOrders(snapshot.orders);
        }
      });
      void getQueuedKitchenActions(tenantSlug).then((actions) => setQueuedActionCount(actions.length));
    }, 0);
    return () => window.clearTimeout(setupTimer);
  }, [tenantSlug]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      setOrders((current) =>
        current.map((order) => {
          const elapsedSeconds = order.elapsed_seconds + 1;
          const urgency = urgencyForSeconds(elapsedSeconds);
          return { ...order, elapsed_seconds: elapsedSeconds, urgency, flash: urgency === "red" };
        }),
      );
    }, 1000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    function handleOnline() {
      setConnectionState("connecting");
      void syncKitchenActions();
    }
    function handleOffline() {
      setConnectionState("offline");
      setError("Hors-ligne : données cuisine sécurisées localement");
    }
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, [syncKitchenActions]);

  useEffect(() => {
    if (!managerToken) {
      const missingTokenTimer = window.setTimeout(() => {
        setConnectionState("offline");
        setError("Token manager requis.");
      }, 0);
      return () => window.clearTimeout(missingTokenTimer);
    }

    const source = new EventSource(buildKitchenStreamUrl(tenantSlug, managerToken));
    source.addEventListener("open", () => {
      setConnectionState("live");
      setError(null);
      void syncKitchenActions();
    });
    source.addEventListener("kitchen-orders", (event) => {
      try {
        const payload = JSON.parse(event.data) as KitchenStreamPayload;
        const incomingIds = new Set(payload.orders.map((order) => order.id));
        const hasNewAlert = payload.orders.some(
          (order) => order.audio.play && !knownOrderIds.current.has(order.id),
        );
        knownOrderIds.current = incomingIds;
        setOrders(payload.orders);
        void saveKitchenSnapshot(tenantSlug, payload);
        if (audioArmedRef.current && hasNewAlert) {
          playBeep();
        }
      } catch {
        setError("Le flux cuisine a envoyé une donnée illisible.");
      }
    });
    source.addEventListener("error", () => {
      setConnectionState("offline");
      setError("Hors-ligne : données cuisine sécurisées localement");
    });
    return () => source.close();
  }, [managerToken, syncKitchenActions, tenantSlug]);

  const groupedOrders = useMemo(
    () => ({
      red: orders.filter((order) => order.urgency === "red"),
      amber: orders.filter((order) => order.urgency === "amber"),
      green: orders.filter((order) => order.urgency === "green"),
    }),
    [orders],
  );

  function toggleAudio() {
    setAudioArmed((current) => {
      audioArmedRef.current = !current;
      return !current;
    });
  }

  async function handleReady(orderId: string) {
    setReadyOrderId(orderId);
    setError(null);
    if (!managerToken || !navigator.onLine) {
      const queue = await enqueueKitchenReady(tenantSlug, orderId);
      setQueuedActionCount(queue.length);
      setOrders((current) => current.filter((order) => order.id !== orderId));
      setReadyOrderId(null);
      return;
    }
    try {
      await markKitchenOrderReady({ tenantSlug, token: managerToken, orderId });
      setOrders((current) => current.filter((order) => order.id !== orderId));
    } catch (readyError) {
      if (readyError instanceof TypeError) {
        const queue = await enqueueKitchenReady(tenantSlug, orderId);
        setQueuedActionCount(queue.length);
        setOrders((current) => current.filter((order) => order.id !== orderId));
        setConnectionState("offline");
      } else {
        setError(readyError instanceof ApiError ? readyError.message : "Mise à jour impossible.");
      }
    } finally {
      setReadyOrderId(null);
    }
  }

  const connectionLabel =
    connectionState === "live"
      ? "En ligne"
      : connectionState === "offline"
        ? "Hors-ligne : données sécurisées localement"
        : "Connexion...";

  return (
    <main className="kds-shell">
      <header className="kds-header">
        <div><p className="eyebrow">Kitchen Display System</p><h1>{tenantSlug}</h1></div>
        <nav className="kds-actions" aria-label="Contrôles cuisine">
          <span className={`kds-status kds-status--${connectionState}`}>
            {connectionState === "offline" ? <WifiOff aria-hidden="true" size={16} /> : <PlugZap aria-hidden="true" size={16} />}
            {connectionLabel}
          </span>
          <button className="kds-audio" onClick={toggleAudio} type="button"><Volume2 aria-hidden="true" size={16} />{audioArmed ? "Audio actif" : "Activer audio"}</button>
        </nav>
      </header>

      {error ? <p className="kds-banner">{error}</p> : null}
      {queuedActionCount ? <p className="kds-banner">{queuedActionCount} action(s) prête(s) à synchroniser.</p> : null}

      <section className="kds-grid" aria-label="Commandes cuisine actives">
        {(["red", "amber", "green"] as const).map((group) => (
          <div className={`kds-lane kds-lane--${group}`} key={group}>
            <h2>{LANE_LABELS[group]} <span>{groupedOrders[group].length}</span></h2>
            {groupedOrders[group].map((order) => (
              <article className={order.flash ? `kds-ticket kds-ticket--${group} kds-ticket--flash` : `kds-ticket kds-ticket--${group}`} key={order.id}>
                <div className="kds-ticket-head"><strong>Table {order.table_number}</strong><span><Clock3 aria-hidden="true" size={18} />{formatElapsed(order.elapsed_seconds)}</span></div>
                <ul>
                  {order.items.map((item) => (
                    <li key={item.id}>
                      <div><span>{item.quantity}x</span><strong>{item.name}</strong></div>
                      {item.special_instructions ? <p className="kds-modifier">MODIF · {item.special_instructions}</p> : null}
                    </li>
                  ))}
                </ul>
                {(order.modification_callouts ?? []).map((callout) => (
                  <div className="kds-modification-callout" key={`${order.id}-${String(callout.created_at ?? callout.reason)}`}>
                    <strong>MODIFICATION PRIORITAIRE</strong>
                    <span>{String(callout.reason ?? "Vérifier les changements avec le serveur.")}</span>
                  </div>
                ))}
                {order.audio.play ? <p className="kds-alert"><Bell aria-hidden="true" size={15} />Nouvelle commande</p> : null}
                <button className="kds-ready" disabled={readyOrderId === order.id} onClick={() => void handleReady(order.id)} type="button"><PackageCheck aria-hidden="true" size={24} />{readyOrderId === order.id ? "VALIDATION" : "PRÊT"}</button>
              </article>
            ))}
          </div>
        ))}
      </section>
    </main>
  );
}
