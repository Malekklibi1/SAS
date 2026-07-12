"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { CheckCircle2, Clock3, RefreshCw, ShieldCheck, ShieldX, Wifi, WifiOff, X } from "lucide-react";

import {
  ApiError,
  claimWorkflowOrder,
  fetchServiceTableGrid,
  transferWorkflowOrder,
  verifyWorkflowOrder,
  type ServiceTableStatus,
} from "@/lib/api";
import { ServerOrderActions } from "@/components/RoleCoordination";
import {
  enqueueWorkflowAction,
  getQueuedWorkflowActions,
  removeQueuedWorkflowAction,
} from "@/lib/offlineOrders";

type ServerGridProps = {
  tenantSlug: string;
};

type VenueNetworkProof = {
  connectedBssid?: string;
  gatewayPublicIp?: string;
};

const STATUS_LABELS: Record<ServiceTableStatus["status"], string> = {
  vacant: "Libre",
  active: "Active",
  bill_requested: "Addition demandée",
  emergency_call: "Appel urgent",
};

function formatElapsed(seconds: number | null): string {
  if (seconds === null) {
    return "--:--";
  }
  const minutes = Math.floor(seconds / 60);
  return `${minutes}:${String(seconds % 60).padStart(2, "0")}`;
}

function readNetworkProof(tenantSlug: string): VenueNetworkProof {
  try {
    const raw = window.localStorage.getItem(`restaurant-saas:network-proof:${tenantSlug}`);
    return raw ? (JSON.parse(raw) as VenueNetworkProof) : {};
  } catch {
    return {};
  }
}

export function ServerGrid({ tenantSlug }: ServerGridProps) {
  const [token, setToken] = useState<string | null>(null);
  const [networkProof, setNetworkProof] = useState<VenueNetworkProof>({});
  const [tables, setTables] = useState<ServiceTableStatus[]>([]);
  const [selectedTableId, setSelectedTableId] = useState<string | null>(null);
  const [networkVerified, setNetworkVerified] = useState(false);
  const [isOnline, setIsOnline] = useState(true);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busyOrderId, setBusyOrderId] = useState<string | null>(null);
  const [queuedActionCount, setQueuedActionCount] = useState(0);

  useEffect(() => {
    const setupTimer = window.setTimeout(() => {
      setToken(
        window.localStorage.getItem(`server-token:${tenantSlug}`) ??
          window.localStorage.getItem(`manager-token:${tenantSlug}`),
      );
      setNetworkProof(readNetworkProof(tenantSlug));
      setIsOnline(navigator.onLine);
      try {
        const cached = window.localStorage.getItem(`restaurant-saas:server-grid:${tenantSlug}`);
        if (cached) {
          setTables(JSON.parse(cached) as ServiceTableStatus[]);
        }
      } catch {
        // A corrupt cache is ignored; the authenticated API remains authoritative.
      }
    }, 0);
    return () => window.clearTimeout(setupTimer);
  }, [tenantSlug]);

  const syncWorkflowActions = useCallback(async () => {
    if (!token || !navigator.onLine) return;
    const actions = await getQueuedWorkflowActions(tenantSlug);
    setQueuedActionCount(actions.length);
    for (const action of actions) {
      if (action.action === "payment") continue;
      try {
        if (action.action === "claim") {
          await claimWorkflowOrder({ tenantSlug, token, orderId: action.orderId });
        } else if (action.action === "verify") {
          await verifyWorkflowOrder({ tenantSlug, token, orderId: action.orderId });
        } else {
          await transferWorkflowOrder({
            tenantSlug,
            token,
            orderId: action.orderId,
            targetTableId: String(action.payload.targetTableId),
            expectedStateVersion: Number(action.payload.expectedStateVersion),
            reason: String(action.payload.reason),
          });
        }
        const remaining = await removeQueuedWorkflowAction(tenantSlug, action.id);
        setQueuedActionCount(remaining.length);
      } catch (syncError) {
        if (syncError instanceof TypeError) return;
        if (syncError instanceof ApiError && [404, 409, 423].includes(syncError.status)) {
          const remaining = await removeQueuedWorkflowAction(tenantSlug, action.id);
          setQueuedActionCount(remaining.length);
          continue;
        }
        return;
      }
    }
  }, [tenantSlug, token]);

  const loadTables = useCallback(async () => {
    if (!token) {
      setNetworkVerified(false);
      setError("Session manager requise sur ce terminal.");
      return;
    }
    setIsLoading(true);
    try {
      const response = await fetchServiceTableGrid({
        tenantSlug,
        token,
        connectedBssid: networkProof.connectedBssid,
        gatewayPublicIp: networkProof.gatewayPublicIp,
      });
      setTables(response);
      setNetworkVerified(true);
      setIsOnline(true);
      setError(null);
      window.localStorage.setItem(`restaurant-saas:server-grid:${tenantSlug}`, JSON.stringify(response));
      await syncWorkflowActions();
    } catch (loadError) {
      if (loadError instanceof TypeError) {
        setIsOnline(false);
        setError("Hors-ligne : dernier plan de salle sécurisé localement.");
      } else if (loadError instanceof ApiError && loadError.status === 403) {
        setNetworkVerified(false);
        setError("Empreinte Wi-Fi non conforme au réseau de l'établissement.");
      } else {
        setError(loadError instanceof ApiError ? loadError.message : "Plan de salle indisponible.");
      }
    } finally {
      setIsLoading(false);
    }
  }, [networkProof.connectedBssid, networkProof.gatewayPublicIp, syncWorkflowActions, tenantSlug, token]);

  useEffect(() => {
    const initialTimer = window.setTimeout(() => void loadTables(), 0);
    const refreshTimer = window.setInterval(() => void loadTables(), 4000);
    function handleOnline() {
      setIsOnline(true);
      void loadTables();
    }
    function handleOffline() {
      setIsOnline(false);
    }
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    return () => {
      window.clearTimeout(initialTimer);
      window.clearInterval(refreshTimer);
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, [loadTables]);

  const selectedTable = useMemo(
    () => tables.find((table) => table.id === selectedTableId) ?? null,
    [selectedTableId, tables],
  );

  async function handleClaim(orderId: string) {
    if (!token) return;
    setBusyOrderId(orderId);
    try {
      await claimWorkflowOrder({ tenantSlug, token, orderId });
      await loadTables();
    } catch (claimError) {
      if (claimError instanceof TypeError) {
        setQueuedActionCount((await enqueueWorkflowAction({ tenantSlug, orderId, action: "claim", payload: {} })).length);
        setError("Hors-ligne : prise de possession sécurisée localement.");
      } else {
        setError(claimError instanceof ApiError ? claimError.message : "Prise de possession impossible.");
      }
    } finally {
      setBusyOrderId(null);
    }
  }

  async function handleTransfer(orderId: string, targetTableId: string) {
    if (!token || !selectedTable?.state_version) return;
    setBusyOrderId(orderId);
    try {
      await transferWorkflowOrder({
        tenantSlug,
        token,
        orderId,
        targetTableId,
        expectedStateVersion: selectedTable.state_version,
        reason: "Transfert opérationnel depuis le plan de salle",
      });
      setSelectedTableId(targetTableId);
      await loadTables();
    } catch (transferError) {
      if (transferError instanceof TypeError) {
        setQueuedActionCount((await enqueueWorkflowAction({ tenantSlug, orderId, action: "transfer", payload: { targetTableId, expectedStateVersion: selectedTable.state_version, reason: "Transfert hors-ligne depuis le plan de salle" } })).length);
        setError("Hors-ligne : transfert sécurisé localement.");
      } else {
        setError(transferError instanceof ApiError ? transferError.message : "Transfert impossible.");
      }
    } finally {
      setBusyOrderId(null);
    }
  }

  async function handleVerify(orderId: string) {
    if (!token) return;
    setBusyOrderId(orderId);
    try {
      await verifyWorkflowOrder({ tenantSlug, token, orderId });
      await loadTables();
    } catch (verifyError) {
      if (verifyError instanceof TypeError) {
        setQueuedActionCount((await enqueueWorkflowAction({ tenantSlug, orderId, action: "verify", payload: {} })).length);
        setError("Hors-ligne : validation sécurisée localement.");
      } else {
        setError(verifyError instanceof ApiError ? verifyError.message : "Validation impossible.");
      }
    } finally {
      setBusyOrderId(null);
    }
  }

  return (
    <main className="server-shell">
      <header className="server-header">
        <div><p className="eyebrow">Service Mobile</p><h1>Plan de Salle · {tenantSlug}</h1></div>
        <div className="server-controls">
          <span className={isOnline ? "server-network server-network--live" : "server-network"}>
            {isOnline ? <Wifi aria-hidden="true" size={20} /> : <WifiOff aria-hidden="true" size={20} />}
            {isOnline ? "En ligne" : "Hors-ligne"}
          </span>
          <button aria-label="Actualiser" disabled={isLoading} onClick={() => void loadTables()} type="button">
            <RefreshCw aria-hidden="true" size={22} />
          </button>
        </div>
      </header>

      {error && networkVerified ? <p className="server-banner">{error}</p> : null}
      {queuedActionCount ? <p className="server-banner">{queuedActionCount} action(s) de salle en attente de synchronisation.</p> : null}

      <section className="server-table-grid" aria-label="État des tables">
        {tables.map((table) => (
          <button className={`server-table server-table--${table.status}`} key={table.id} onClick={() => setSelectedTableId(table.id)} type="button">
            <span>Table</span>
            <strong>{table.table_number}</strong>
            <small>{STATUS_LABELS[table.status]}</small>
            {table.oldest_order_seconds !== null ? <time><Clock3 aria-hidden="true" size={17} />{formatElapsed(table.oldest_order_seconds)}</time> : null}
          </button>
        ))}
      </section>

      {selectedTable ? (
        <aside className="server-table-drawer" aria-live="polite">
          <div className="server-table-summary"><span>Table {selectedTable.table_number}</span><strong>{STATUS_LABELS[selectedTable.status]}</strong><small>{selectedTable.active_order_count} commande(s) active(s)</small></div>
          {selectedTable.active_order_id ? (
            <>
              <ServerOrderActions
                busy={busyOrderId === selectedTable.active_order_id}
                claimed={selectedTable.claimed_by_me}
                currentTableId={selectedTable.id}
                onClaim={handleClaim}
                onTransfer={handleTransfer}
                orderId={selectedTable.active_order_id}
                tables={tables}
              />
              {selectedTable.lifecycle_status === "pending_verification" ? (
                <button className="server-verify-order" disabled={busyOrderId === selectedTable.active_order_id} onClick={() => void handleVerify(selectedTable.active_order_id!)} type="button"><CheckCircle2 aria-hidden="true" size={19} /> Valider la commande</button>
              ) : null}
            </>
          ) : null}
          <button aria-label="Fermer" className="server-drawer-close" onClick={() => setSelectedTableId(null)} type="button"><X aria-hidden="true" size={24} /></button>
        </aside>
      ) : null}

      {!networkVerified ? (
        <section className="server-lockout" aria-live="assertive">
          <div><ShieldX aria-hidden="true" size={54} /><p className="eyebrow">Accès verrouillé</p><h2>Terminal hors du Wi-Fi autorisé</h2><p>{error ?? "Vérification de l'empreinte réseau en cours."}</p><button onClick={() => void loadTables()} type="button"><ShieldCheck aria-hidden="true" size={21} />Vérifier le réseau</button></div>
        </section>
      ) : null}
    </main>
  );
}
