import { ServerGrid } from "@/components/ServerGrid";
import { getTenantSlugFromHeaders } from "@/lib/tenant";

export const dynamic = "force-dynamic";

export default async function ServerPage() {
  const tenantSlug = await getTenantSlugFromHeaders();
  if (!tenantSlug) {
    return <main className="server-shell"><section className="menu-state"><h1>Service indisponible</h1><p>Tenant introuvable.</p></section></main>;
  }
  return <ServerGrid tenantSlug={tenantSlug} />;
}
