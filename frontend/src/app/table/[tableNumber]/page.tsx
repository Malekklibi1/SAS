import { Utensils } from "lucide-react";

import { fetchPublicMenu } from "@/lib/api";
import { getTenantSlugFromHeaders } from "@/lib/tenant";
import { TableMenuClient } from "@/components/TableMenuClient";

export const dynamic = "force-dynamic";

type TableMenuPageProps = {
  params: Promise<{
    tableNumber: string;
  }>;
  searchParams: Promise<{
    qr_token?: string;
  }>;
};

export default async function TableMenuPage({ params, searchParams }: TableMenuPageProps) {
  const [{ tableNumber }, { qr_token: qrToken }, tenantSlug] = await Promise.all([
    params,
    searchParams,
    getTenantSlugFromHeaders(),
  ]);

  if (!tenantSlug || !qrToken) {
    return (
      <main className="menu-shell">
        <section className="menu-state">
          <Utensils aria-hidden="true" size={30} />
          <h1>Menu Unavailable</h1>
          <p>This QR code is missing tenant or table verification.</p>
        </section>
      </main>
    );
  }

  const menu = await fetchPublicMenu({
    tenantSlug,
    tableNumber,
    qrToken,
  }).catch(() => null);

  if (!menu) {
    return (
      <main className="menu-shell">
        <section className="menu-state">
          <Utensils aria-hidden="true" size={30} />
          <h1>Menu Temporarily Unavailable</h1>
          <p>The cafe network is unstable. Please refresh when the connection returns.</p>
        </section>
      </main>
    );
  }

  return (
    <TableMenuClient
      hasPowerOutlet={menu.has_power_outlet}
      isQuietZone={menu.is_quiet_zone}
      items={menu.items}
      categories={menu.categories}
      menuVersion={menu.menu_version}
      minimumSpendAmount={menu.minimum_spend_amount}
      promoBanner={menu.promo_banner}
      qrToken={qrToken}
      recommendedPairings={menu.recommended_pairings}
      tableId={menu.table_id}
      tableNumber={menu.table_number}
      tenantName={menu.tenant_name}
      tenantSlug={tenantSlug}
      wifiPassword={menu.wifi_password}
      wifiSsid={menu.wifi_ssid}
    />
  );
}
