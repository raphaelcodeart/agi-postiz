import { NextRequest, NextResponse } from "next/server";
import {
  getBackendInternalUrl,
  getPortalPublicBaseUrl,
  MAMIFY_ATTEMPT_COOKIE_NAME,
  MAMIFY_ATTEMPT_COOKIE_PATH,
  PORTAL_SESSION_COOKIE_NAME,
} from "@/lib/env";
import { isMamifyErrorCode } from "@/lib/portal/mamify-errors";

export const dynamic = "force-dynamic";

/**
 * Ritorno da Mamify: passa tutto al backend, che verifica e risponde con la
 * sessione nuova. Il cookie del tentativo si cancella in ogni caso, il tentativo
 * vale una volta sola.
 *
 * Non registrare mai request.url: contiene il codice di autorizzazione. Nginx fa
 * lo stesso per questo indirizzo (infrastructure/nginx/nginx.conf).
 */
export async function GET(request: NextRequest) {
  const publicBase = getPortalPublicBaseUrl();
  const params = request.nextUrl.searchParams;

  let sessionToken: string | null = null;
  let destination = "/portal";
  let detail: unknown;
  try {
    const backendResponse = await fetch(
      `${getBackendInternalUrl()}/api/v1/portal/auth/mamify/complete`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Real-IP": request.headers.get("x-real-ip") ?? "",
        },
        body: JSON.stringify({
          attempt_id: request.cookies.get(MAMIFY_ATTEMPT_COOKIE_NAME)?.value ?? null,
          code: params.get("code"),
          state: params.get("state"),
          error: params.get("error"),
        }),
        cache: "no-store",
      }
    );
    const payload = await backendResponse.json().catch(() => null);
    if (backendResponse.ok && payload?.access_token) {
      sessionToken = payload.access_token;
      destination = payload.next ?? destination;
    } else {
      detail = payload?.detail;
    }
  } catch {
    detail = null;
  }

  const target = new URL(sessionToken ? destination : "/portal/login", publicBase);
  if (!sessionToken) {
    target.searchParams.set("errore", isMamifyErrorCode(detail) ? detail : "non_disponibile");
  }

  const response = NextResponse.redirect(target);
  response.headers.set("Cache-Control", "no-store");
  response.headers.set("Referrer-Policy", "no-referrer");
  const cookieBase = {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax" as const,
  };
  response.cookies.set(MAMIFY_ATTEMPT_COOKIE_NAME, "", {
    ...cookieBase,
    path: MAMIFY_ATTEMPT_COOKIE_PATH,
    maxAge: 0,
  });
  if (sessionToken) {
    response.cookies.set(PORTAL_SESSION_COOKIE_NAME, sessionToken, {
      ...cookieBase,
      path: "/",
      // Matches ACCESS_TOKEN_EXPIRE_MINUTES default (7 days) in apps/api/app/core/config.py
      maxAge: 60 * 60 * 24 * 7,
    });
  }
  return response;
}
