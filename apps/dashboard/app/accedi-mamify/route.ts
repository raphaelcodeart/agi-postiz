import { NextRequest, NextResponse } from "next/server";
import {
  getBackendInternalUrl,
  getPortalPublicBaseUrl,
  MAMIFY_ATTEMPT_COOKIE_NAME,
  MAMIFY_ATTEMPT_COOKIE_PATH,
} from "@/lib/env";
import { isMamifyErrorCode } from "@/lib/portal/mamify-errors";

export const dynamic = "force-dynamic";

/**
 * Inizio di "Accedi con Mamify".
 *
 * state e code_verifier restano sul backend (apps/api/app/services/mamify_sso.py):
 * il browser riceve solo l'identificativo opaco del tentativo, in un cookie che
 * torna soltanto al callback. SameSite=Lax e non Strict, altrimenti al ritorno
 * da Mamify il browser non lo manderebbe.
 */
export async function GET(request: NextRequest) {
  const publicBase = getPortalPublicBaseUrl();
  const next = request.nextUrl.searchParams.get("next");

  // L'app risponde anche su altri nomi, ma Mamify riporta sempre a quello
  // pubblico: un cookie messo altrove al ritorno non ci sarebbe.
  const host = request.headers.get("host");
  if (host && host !== new URL(publicBase).host) {
    const canonical = new URL("/accedi-mamify", publicBase);
    if (next) canonical.searchParams.set("next", next);
    return NextResponse.redirect(canonical);
  }

  let detail: unknown;
  try {
    const backendResponse = await fetch(`${getBackendInternalUrl()}/api/v1/portal/auth/mamify/start`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Real-IP": request.headers.get("x-real-ip") ?? "",
      },
      body: JSON.stringify({ next: next?.slice(0, 500) ?? null }),
      cache: "no-store",
    });
    const payload = await backendResponse.json().catch(() => null);
    if (backendResponse.ok && payload?.authorize_url && payload?.attempt_id) {
      const response = NextResponse.redirect(payload.authorize_url);
      response.headers.set("Cache-Control", "no-store");
      response.cookies.set(MAMIFY_ATTEMPT_COOKIE_NAME, payload.attempt_id, {
        httpOnly: true,
        secure: process.env.NODE_ENV === "production",
        sameSite: "lax",
        path: MAMIFY_ATTEMPT_COOKIE_PATH,
        maxAge: 60 * 20,
      });
      return response;
    }
    detail = payload?.detail;
  } catch {
    detail = null;
  }

  const login = new URL("/portal/login", publicBase);
  login.searchParams.set("errore", isMamifyErrorCode(detail) ? detail : "non_disponibile");
  return NextResponse.redirect(login);
}
