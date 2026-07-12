import { headers } from "next/headers";

function extractTenantSlug(host: string, rootDomain: string): string | null {
  const hostname = host.split(":")[0]?.toLowerCase() ?? "";
  const normalizedRoot = rootDomain.toLowerCase().replace(/^\.+|\.+$/g, "");

  if (hostname.endsWith(".localhost")) {
    return hostname.replace(".localhost", "");
  }

  const suffix = `.${normalizedRoot}`;
  if (hostname.endsWith(suffix)) {
    const candidate = hostname.slice(0, -suffix.length);
    return candidate && !candidate.includes(".") ? candidate : null;
  }

  return null;
}

export async function getTenantSlugFromHeaders(): Promise<string | null> {
  const requestHeaders = await headers();
  return (
    requestHeaders.get("x-tenant-slug") ??
    extractTenantSlug(requestHeaders.get("host") ?? "", process.env.NEXT_PUBLIC_ROOT_DOMAIN ?? "domain.tn")
  );
}

