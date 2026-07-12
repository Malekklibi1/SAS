import { ManagerDashboard } from "@/components/ManagerDashboard";
import { getTenantSlugFromHeaders } from "@/lib/tenant";

export const dynamic = "force-dynamic";

export default async function DashboardPage() {
  const tenantSlug = await getTenantSlugFromHeaders();

  if (!tenantSlug) {
    return (
      <main className="dashboard-shell">
        <section className="login-panel">
          <h1>Tenant Not Found</h1>
          <p className="empty-state">Open this dashboard from a tenant subdomain.</p>
        </section>
      </main>
    );
  }

  return <ManagerDashboard tenantSlug={tenantSlug} />;
}

