"use client";

import { useMemo, useState } from "react";
import {
  ArrowRightLeft,
  Banknote,
  Check,
  ChefHat,
  CircleDot,
  LockKeyhole,
  ReceiptText,
  ShieldCheck,
  Split,
} from "lucide-react";

import type {
  OrderLifecycleStatus,
  ServiceTableStatus,
  WorkflowOrder,
} from "@/lib/api";
import { formatTnd } from "@/lib/format";

const LIFECYCLE_STEPS: Array<{ status: OrderLifecycleStatus; label: string }> = [
  { status: "pending_verification", label: "Envoyée" },
  { status: "verified_by_server", label: "Validée" },
  { status: "in_kitchen", label: "En cuisine" },
  { status: "ready", label: "Prête" },
  { status: "partially_paid", label: "Paiement partiel" },
  { status: "completed", label: "Terminée" },
];

function lifecycleIndex(status: OrderLifecycleStatus): number {
  if (status === "cancelled") return -1;
  return LIFECYCLE_STEPS.findIndex((step) => step.status === status);
}

export function useOrderPermissions(order: WorkflowOrder | null) {
  return useMemo(
    () => ({
      canClientModify: order?.lifecycle_status === "pending_verification",
      isReadOnly: Boolean(order && order.lifecycle_status !== "pending_verification"),
      isClosed: order?.lifecycle_status === "completed" || order?.lifecycle_status === "cancelled",
    }),
    [order],
  );
}

export function ClientOrderLifecycle({
  order,
  onDismiss,
}: {
  order: WorkflowOrder;
  onDismiss: () => void;
}) {
  const { canClientModify } = useOrderPermissions(order);
  const activeIndex = lifecycleIndex(order.lifecycle_status);
  return (
    <aside className="client-lifecycle" aria-live="polite">
      <header>
        <div>
          {canClientModify ? <CircleDot aria-hidden="true" size={19} /> : <LockKeyhole aria-hidden="true" size={19} />}
          <div>
            <strong>{canClientModify ? "Commande en attente de validation" : "Commande prise en charge"}</strong>
            <span>Suivi {order.tracking_hash.slice(0, 12)}</span>
          </div>
        </div>
        <button onClick={onDismiss} type="button">Masquer</button>
      </header>
      {!canClientModify ? (
        <p className="client-lock-alert"><ShieldCheck aria-hidden="true" size={17} /> Les modifications sont verrouillées. Appelez le serveur pour tout changement.</p>
      ) : null}
      <ol className="lifecycle-timeline">
        {LIFECYCLE_STEPS.map((step, index) => (
          <li className={index <= activeIndex ? "lifecycle-step lifecycle-step--done" : "lifecycle-step"} key={step.status}>
            <span>{index < activeIndex ? <Check aria-hidden="true" size={13} /> : index + 1}</span>
            <small>{step.label}</small>
          </li>
        ))}
      </ol>
    </aside>
  );
}

export function ServerOrderActions({
  orderId,
  currentTableId,
  tables,
  claimed,
  busy,
  onClaim,
  onTransfer,
}: {
  orderId: string;
  currentTableId: string;
  tables: ServiceTableStatus[];
  claimed: boolean;
  busy: boolean;
  onClaim: (orderId: string) => Promise<void>;
  onTransfer: (orderId: string, targetTableId: string) => Promise<void>;
}) {
  const [transferOpen, setTransferOpen] = useState(false);
  const [targetTableId, setTargetTableId] = useState("");
  const targetTables = tables.filter((table) => table.id !== currentTableId);
  return (
    <div className="server-order-actions">
      <button disabled={busy || claimed} onClick={() => void onClaim(orderId)} type="button">
        <ShieldCheck aria-hidden="true" size={18} />
        {claimed ? "Session possédée" : "Prendre possession"}
      </button>
      <button disabled={busy} onClick={() => setTransferOpen((current) => !current)} type="button">
        <ArrowRightLeft aria-hidden="true" size={18} /> Transférer la table
      </button>
      {transferOpen ? (
        <div className="server-transfer-control">
          <select aria-label="Nouvelle table" onChange={(event) => setTargetTableId(event.target.value)} value={targetTableId}>
            <option value="">Choisir une table</option>
            {targetTables.map((table) => <option key={table.id} value={table.id}>Table {table.table_number}</option>)}
          </select>
          <button disabled={!targetTableId || busy} onClick={() => void onTransfer(orderId, targetTableId)} type="button">Confirmer</button>
        </div>
      ) : null}
    </div>
  );
}

export function CashierPaymentPanel({
  orders,
  busyOrderId,
  onPay,
}: {
  orders: WorkflowOrder[];
  busyOrderId: string | null;
  onPay: (input: {
    order: WorkflowOrder;
    amountTtc: string;
    receivedAmount: string;
    paymentMethod: "cash" | "digital";
    selectedOrderItemIds: string[];
  }) => Promise<void>;
}) {
  const [selectedOrderId, setSelectedOrderId] = useState(orders[0]?.id ?? "");
  const [receivedAmount, setReceivedAmount] = useState("");
  const [splitEnabled, setSplitEnabled] = useState(false);
  const [selectedLineIds, setSelectedLineIds] = useState<string[]>([]);
  const [paymentMethod, setPaymentMethod] = useState<"cash" | "digital">("cash");
  const order = orders.find((candidate) => candidate.id === selectedOrderId) ?? orders[0] ?? null;
  const selectedLineTotal = order
    ? order.items
        .filter((line) => selectedLineIds.includes(line.id))
        .reduce((sum, line) => sum + Number(line.line_total_ttc), 0)
    : 0;
  const amountDue = order
    ? splitEnabled && selectedLineIds.length
      ? selectedLineTotal + Number(order.tax_stamp_amount)
      : Number(order.amount_outstanding)
    : 0;
  const received = Number(receivedAmount || 0);
  const changeDue = Math.max(0, received - amountDue);

  return (
    <section className="cashier-hub" aria-labelledby="cashier-hub-title">
      <header><div><p className="eyebrow">Encaissement résilient</p><h2 id="cashier-hub-title">Cashier Hub</h2></div><Banknote aria-hidden="true" size={22} /></header>
      {!order ? <p className="empty-state">Aucune note prête à encaisser.</p> : (
        <>
          <div className="cashier-controls">
            <label>Commande<select onChange={(event) => { setSelectedOrderId(event.target.value); setSelectedLineIds([]); setReceivedAmount(""); }} value={order.id}>{orders.map((candidate) => <option key={candidate.id} value={candidate.id}>Table {candidate.table_number} · {formatTnd(candidate.amount_outstanding)}</option>)}</select></label>
            <label>Mode<select onChange={(event) => setPaymentMethod(event.target.value as "cash" | "digital")} value={paymentMethod}><option value="cash">Espèces</option><option value="digital">Paiement digital</option></select></label>
            <label>Billet Reçu (TND)<input inputMode="decimal" min="0" onChange={(event) => setReceivedAmount(event.target.value)} placeholder={amountDue.toFixed(3)} step="0.001" type="number" value={receivedAmount} /></label>
            <div className="change-due"><span>Monnaie à rendre</span><strong>{formatTnd(changeDue)}</strong></div>
          </div>
          <label className="split-bill-toggle"><input checked={splitEnabled} onChange={(event) => { setSplitEnabled(event.target.checked); setSelectedLineIds([]); }} type="checkbox" /><span aria-hidden="true" /><div><strong><Split aria-hidden="true" size={16} /> Diviser la Note</strong><small>Crée une sous-facture et un hash Z-Report autonome.</small></div></label>
          {splitEnabled ? <div className="split-line-list">{order.items.filter((line) => line.item_status !== "canceled").map((line) => <label key={line.id}><input checked={selectedLineIds.includes(line.id)} onChange={(event) => setSelectedLineIds((current) => event.target.checked ? [...current, line.id] : current.filter((id) => id !== line.id))} type="checkbox" /><span>{line.quantity}× {line.name}</span><strong>{formatTnd(line.line_total_ttc)}</strong></label>)}</div> : null}
          <footer><div><span>Total à encaisser</span><strong>{formatTnd(amountDue)}</strong></div><button disabled={busyOrderId === order.id || amountDue <= 0 || (paymentMethod === "cash" && received < amountDue)} onClick={() => void onPay({ order, amountTtc: amountDue.toFixed(3), receivedAmount: paymentMethod === "cash" ? received.toFixed(3) : amountDue.toFixed(3), paymentMethod, selectedOrderItemIds: splitEnabled ? selectedLineIds : [] })} type="button"><ReceiptText aria-hidden="true" size={18} />{busyOrderId === order.id ? "Encaissement" : "Valider le paiement"}</button></footer>
        </>
      )}
      <div className="cashier-role-strip"><ChefHat aria-hidden="true" size={16} /> Cuisine prépare · Serveur livre · Caisse clôture</div>
    </section>
  );
}
