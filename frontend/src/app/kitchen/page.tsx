import { KitchenDisplay } from "@/components/KitchenDisplay";
import { getTenantSlugFromHeaders } from "@/lib/tenant";

export const dynamic = "force-dynamic";

export default async function KitchenPage() {
  const tenantSlug = await getTenantSlugFromHeaders();

  if (!tenantSlug) {
    return (
      <main className="kds-shell">
        <section className="menu-state">
          <h1>Kitchen Unavailable</h1>
          <p>Open this display from a tenant subdomain.</p>
        </section>
      </main>
    );
  }

  return <KitchenDisplay tenantSlug={tenantSlug} />;
}
