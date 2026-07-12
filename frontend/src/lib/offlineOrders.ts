import type { KitchenStreamPayload, PublicOrderInput } from "@/lib/api";

export type QueuedOrder = PublicOrderInput & {
  queuedAt: string;
  synced_offline: false;
  lastError?: string;
};

export type KitchenSnapshot = KitchenStreamPayload & {
  tenantSlug: string;
  cachedAt: string;
};

export type QueuedKitchenAction = {
  id: string;
  tenantSlug: string;
  orderId: string;
  action: "mark_ready";
  queuedAt: string;
  synced_offline: false;
};

export type QueuedWorkflowAction = {
  id: string;
  tenantSlug: string;
  orderId: string;
  action: "claim" | "verify" | "transfer" | "payment";
  payload: Record<string, unknown>;
  queuedAt: string;
  synced_offline: false;
};

const DB_NAME = "restaurant-saas-offline";
const DB_VERSION = 3;
const ORDERS_STORE = "orders";
const KITCHEN_STORE = "kitchenSnapshots";
const KITCHEN_ACTIONS_STORE = "kitchenActions";
const WORKFLOW_ACTIONS_STORE = "workflowActions";
const FALLBACK_QUEUE_KEY = "restaurant-saas:offline-orders";
const FALLBACK_KDS_KEY = "restaurant-saas:kitchen-snapshot";
const FALLBACK_KDS_ACTIONS_KEY = "restaurant-saas:kitchen-actions";
const FALLBACK_WORKFLOW_ACTIONS_KEY = "restaurant-saas:workflow-actions";

function hasIndexedDb(): boolean {
  return typeof window !== "undefined" && "indexedDB" in window;
}

function openDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    if (!hasIndexedDb()) {
      reject(new Error("IndexedDB is not available."));
      return;
    }

    const request = window.indexedDB.open(DB_NAME, DB_VERSION);
    request.onerror = () => reject(request.error ?? new Error("Could not open offline database."));
    request.onsuccess = () => resolve(request.result);
    request.onupgradeneeded = () => {
      const database = request.result;
      if (!database.objectStoreNames.contains(ORDERS_STORE)) {
        database.createObjectStore(ORDERS_STORE, { keyPath: "clientOrderId" });
      }
      if (!database.objectStoreNames.contains(KITCHEN_STORE)) {
        database.createObjectStore(KITCHEN_STORE, { keyPath: "tenantSlug" });
      }
      if (!database.objectStoreNames.contains(KITCHEN_ACTIONS_STORE)) {
        database.createObjectStore(KITCHEN_ACTIONS_STORE, { keyPath: "id" });
      }
      if (!database.objectStoreNames.contains(WORKFLOW_ACTIONS_STORE)) {
        database.createObjectStore(WORKFLOW_ACTIONS_STORE, { keyPath: "id" });
      }
    };
  });
}

function requestToPromise<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onerror = () => reject(request.error ?? new Error("IndexedDB request failed."));
    request.onsuccess = () => resolve(request.result);
  });
}

function readFallbackQueue(): QueuedOrder[] {
  if (typeof window === "undefined") {
    return [];
  }

  try {
    const rawQueue = window.localStorage.getItem(FALLBACK_QUEUE_KEY);
    return rawQueue ? (JSON.parse(rawQueue) as QueuedOrder[]) : [];
  } catch {
    return [];
  }
}

function writeFallbackQueue(queue: QueuedOrder[]): QueuedOrder[] {
  window.localStorage.setItem(FALLBACK_QUEUE_KEY, JSON.stringify(queue));
  return queue;
}

async function readAllQueuedOrders(): Promise<QueuedOrder[]> {
  const database = await openDatabase();
  try {
    const transaction = database.transaction(ORDERS_STORE, "readonly");
    return await requestToPromise<QueuedOrder[]>(transaction.objectStore(ORDERS_STORE).getAll());
  } finally {
    database.close();
  }
}

async function putQueuedOrder(order: QueuedOrder): Promise<void> {
  const database = await openDatabase();
  try {
    const transaction = database.transaction(ORDERS_STORE, "readwrite");
    await requestToPromise(transaction.objectStore(ORDERS_STORE).put(order));
  } finally {
    database.close();
  }
}

async function deleteQueuedOrder(clientOrderId: string): Promise<void> {
  const database = await openDatabase();
  try {
    const transaction = database.transaction(ORDERS_STORE, "readwrite");
    await requestToPromise(transaction.objectStore(ORDERS_STORE).delete(clientOrderId));
  } finally {
    database.close();
  }
}

export async function getQueuedOrders(): Promise<QueuedOrder[]> {
  try {
    return await readAllQueuedOrders();
  } catch {
    return readFallbackQueue();
  }
}

export async function enqueueOrder(order: PublicOrderInput, lastError?: string): Promise<QueuedOrder[]> {
  const queuedOrder: QueuedOrder = {
    ...order,
    queuedAt: new Date().toISOString(),
    synced_offline: false,
    lastError,
  };

  try {
    await putQueuedOrder(queuedOrder);
    return await readAllQueuedOrders();
  } catch {
    const nextQueue = [
      ...readFallbackQueue().filter((item) => item.clientOrderId !== order.clientOrderId),
      queuedOrder,
    ];
    return writeFallbackQueue(nextQueue);
  }
}

export async function removeQueuedOrder(clientOrderId: string): Promise<QueuedOrder[]> {
  try {
    await deleteQueuedOrder(clientOrderId);
    return await readAllQueuedOrders();
  } catch {
    return writeFallbackQueue(
      readFallbackQueue().filter((item) => item.clientOrderId !== clientOrderId),
    );
  }
}

export async function saveKitchenSnapshot(
  tenantSlug: string,
  payload: KitchenStreamPayload,
): Promise<void> {
  const snapshot: KitchenSnapshot = {
    ...payload,
    tenantSlug,
    cachedAt: new Date().toISOString(),
  };

  try {
    const database = await openDatabase();
    try {
      const transaction = database.transaction(KITCHEN_STORE, "readwrite");
      await requestToPromise(transaction.objectStore(KITCHEN_STORE).put(snapshot));
    } finally {
      database.close();
    }
  } catch {
    window.localStorage.setItem(`${FALLBACK_KDS_KEY}:${tenantSlug}`, JSON.stringify(snapshot));
  }
}

export async function readKitchenSnapshot(tenantSlug: string): Promise<KitchenSnapshot | null> {
  try {
    const database = await openDatabase();
    try {
      const transaction = database.transaction(KITCHEN_STORE, "readonly");
      const snapshot = await requestToPromise<KitchenSnapshot | undefined>(
        transaction.objectStore(KITCHEN_STORE).get(tenantSlug),
      );
      return snapshot ?? null;
    } finally {
      database.close();
    }
  } catch {
    try {
      const rawSnapshot = window.localStorage.getItem(`${FALLBACK_KDS_KEY}:${tenantSlug}`);
      return rawSnapshot ? (JSON.parse(rawSnapshot) as KitchenSnapshot) : null;
    } catch {
      return null;
    }
  }
}

function readFallbackKitchenActions(): QueuedKitchenAction[] {
  try {
    const raw = window.localStorage.getItem(FALLBACK_KDS_ACTIONS_KEY);
    return raw ? (JSON.parse(raw) as QueuedKitchenAction[]) : [];
  } catch {
    return [];
  }
}

function writeFallbackKitchenActions(actions: QueuedKitchenAction[]): QueuedKitchenAction[] {
  window.localStorage.setItem(FALLBACK_KDS_ACTIONS_KEY, JSON.stringify(actions));
  return actions;
}

export async function getQueuedKitchenActions(tenantSlug: string): Promise<QueuedKitchenAction[]> {
  try {
    const database = await openDatabase();
    try {
      const transaction = database.transaction(KITCHEN_ACTIONS_STORE, "readonly");
      const actions = await requestToPromise<QueuedKitchenAction[]>(
        transaction.objectStore(KITCHEN_ACTIONS_STORE).getAll(),
      );
      return actions.filter((action) => action.tenantSlug === tenantSlug);
    } finally {
      database.close();
    }
  } catch {
    return readFallbackKitchenActions().filter((action) => action.tenantSlug === tenantSlug);
  }
}

export async function enqueueKitchenReady(
  tenantSlug: string,
  orderId: string,
): Promise<QueuedKitchenAction[]> {
  const action: QueuedKitchenAction = {
    id: `${tenantSlug}:${orderId}:mark_ready`,
    tenantSlug,
    orderId,
    action: "mark_ready",
    queuedAt: new Date().toISOString(),
    synced_offline: false,
  };
  try {
    const database = await openDatabase();
    try {
      const transaction = database.transaction(KITCHEN_ACTIONS_STORE, "readwrite");
      await requestToPromise(transaction.objectStore(KITCHEN_ACTIONS_STORE).put(action));
    } finally {
      database.close();
    }
    return getQueuedKitchenActions(tenantSlug);
  } catch {
    const next = [
      ...readFallbackKitchenActions().filter((queued) => queued.id !== action.id),
      action,
    ];
    writeFallbackKitchenActions(next);
    return next.filter((queued) => queued.tenantSlug === tenantSlug);
  }
}

export async function removeQueuedKitchenAction(
  tenantSlug: string,
  actionId: string,
): Promise<QueuedKitchenAction[]> {
  try {
    const database = await openDatabase();
    try {
      const transaction = database.transaction(KITCHEN_ACTIONS_STORE, "readwrite");
      await requestToPromise(transaction.objectStore(KITCHEN_ACTIONS_STORE).delete(actionId));
    } finally {
      database.close();
    }
    return getQueuedKitchenActions(tenantSlug);
  } catch {
    const next = readFallbackKitchenActions().filter((queued) => queued.id !== actionId);
    writeFallbackKitchenActions(next);
    return next.filter((queued) => queued.tenantSlug === tenantSlug);
  }
}

function readFallbackWorkflowActions(): QueuedWorkflowAction[] {
  try {
    const raw = window.localStorage.getItem(FALLBACK_WORKFLOW_ACTIONS_KEY);
    return raw ? (JSON.parse(raw) as QueuedWorkflowAction[]) : [];
  } catch {
    return [];
  }
}

function writeFallbackWorkflowActions(actions: QueuedWorkflowAction[]): QueuedWorkflowAction[] {
  window.localStorage.setItem(FALLBACK_WORKFLOW_ACTIONS_KEY, JSON.stringify(actions));
  return actions;
}

export async function getQueuedWorkflowActions(tenantSlug: string): Promise<QueuedWorkflowAction[]> {
  try {
    const database = await openDatabase();
    try {
      const transaction = database.transaction(WORKFLOW_ACTIONS_STORE, "readonly");
      const actions = await requestToPromise<QueuedWorkflowAction[]>(
        transaction.objectStore(WORKFLOW_ACTIONS_STORE).getAll(),
      );
      return actions.filter((action) => action.tenantSlug === tenantSlug);
    } finally {
      database.close();
    }
  } catch {
    return readFallbackWorkflowActions().filter((action) => action.tenantSlug === tenantSlug);
  }
}

export async function enqueueWorkflowAction(
  action: Omit<QueuedWorkflowAction, "id" | "queuedAt" | "synced_offline">,
): Promise<QueuedWorkflowAction[]> {
  const queued: QueuedWorkflowAction = {
    ...action,
    id: `${action.tenantSlug}:${action.orderId}:${action.action}:${String(action.payload.expectedStateVersion ?? "latest")}`,
    queuedAt: new Date().toISOString(),
    synced_offline: false,
  };
  try {
    const database = await openDatabase();
    try {
      const transaction = database.transaction(WORKFLOW_ACTIONS_STORE, "readwrite");
      await requestToPromise(transaction.objectStore(WORKFLOW_ACTIONS_STORE).put(queued));
    } finally {
      database.close();
    }
    return getQueuedWorkflowActions(action.tenantSlug);
  } catch {
    const next = [
      ...readFallbackWorkflowActions().filter((candidate) => candidate.id !== queued.id),
      queued,
    ];
    writeFallbackWorkflowActions(next);
    return next.filter((candidate) => candidate.tenantSlug === action.tenantSlug);
  }
}

export async function removeQueuedWorkflowAction(
  tenantSlug: string,
  actionId: string,
): Promise<QueuedWorkflowAction[]> {
  try {
    const database = await openDatabase();
    try {
      const transaction = database.transaction(WORKFLOW_ACTIONS_STORE, "readwrite");
      await requestToPromise(transaction.objectStore(WORKFLOW_ACTIONS_STORE).delete(actionId));
    } finally {
      database.close();
    }
    return getQueuedWorkflowActions(tenantSlug);
  } catch {
    const next = readFallbackWorkflowActions().filter((action) => action.id !== actionId);
    writeFallbackWorkflowActions(next);
    return next.filter((action) => action.tenantSlug === tenantSlug);
  }
}

export function createClientOrderId(tableNumber: string): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return `table-${tableNumber}-${crypto.randomUUID()}`;
  }

  return `table-${tableNumber}-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export function createClientFingerprint(tableNumber: string): string {
  const key = `restaurant-saas:fingerprint:${tableNumber}`;
  const existing = window.localStorage.getItem(key);
  if (existing) {
    return existing;
  }
  const value =
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? `fp-${tableNumber}-${crypto.randomUUID()}`
      : `fp-${tableNumber}-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  window.localStorage.setItem(key, value);
  return value;
}
