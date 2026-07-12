import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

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

export function proxy(request: NextRequest) {
  const requestHeaders = new Headers(request.headers);
  requestHeaders.delete("x-middleware-subrequest");
  const tenantSlug =
    requestHeaders.get("x-tenant-slug") ??
    extractTenantSlug(requestHeaders.get("host") ?? "", process.env.NEXT_PUBLIC_ROOT_DOMAIN ?? "domain.tn");

  if (tenantSlug) {
    requestHeaders.set("x-tenant-slug", tenantSlug);
  }
  requestHeaders.set("x-offline-queue-supported", "indexeddb-v1");

  return NextResponse.next({
    request: {
      headers: requestHeaders,
    },
  });
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
