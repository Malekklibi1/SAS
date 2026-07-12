"use client";

import { RefreshCw } from "lucide-react";

type GlobalErrorProps = {
  reset: () => void;
};

export default function GlobalError({ reset }: GlobalErrorProps) {
  return (
    <main className="dashboard-shell">
      <section className="login-panel">
        <h1>Connection Interrupted</h1>
        <p className="empty-state">The interface stayed safe, but the last request did not finish.</p>
        <button className="primary-button retry-button" onClick={reset} type="button">
          <RefreshCw aria-hidden="true" size={17} />
          Retry
        </button>
      </section>
    </main>
  );
}

