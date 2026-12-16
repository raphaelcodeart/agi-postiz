/**
 * Server-side origin used to reach the FastAPI backend from inside the Next.js
 * server/container (e.g. the Docker service name `http://api:8000`).
 * Falls back to NEXT_PUBLIC_API_URL for local dev where both origins are the same host.
 */
export function getBackendInternalUrl(): string {
  return process.env.API_INTERNAL_URL || process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
}

/** Secret shared with the FastAPI backend to verify admin JWTs (HS256, see app/core/security.py). */
export function getJwtSecret(): string {
  const secret = process.env.SECRET_KEY;
  if (!secret) {
    throw new Error(
      "SECRET_KEY is not set. The dashboard must share the same SECRET_KEY as the FastAPI backend to verify admin sessions."
    );
  }
  return secret;
}

export const SESSION_COOKIE_NAME = "session_token";

/**
 * Separate cookie for end-user portal sessions.
 *
 * Deliberately not the same cookie as the admin session: the two are different
 * audiences on the backend (see `typ` in apps/api/app/core/security.py), and one
 * person can legitimately hold both - an administrator testing the portal would
 * otherwise sign themselves out of the admin dashboard by signing in as a user.
 */
export const PORTAL_SESSION_COOKIE_NAME = "portal_session_token";

/** Il tentativo di "Accedi con Mamify" in corso: serve solo al callback. */
export const MAMIFY_ATTEMPT_COOKIE_NAME = "mamify_attempt";
export const MAMIFY_ATTEMPT_COOKIE_PATH = "/auth/mamify";

/**
 * L'indirizzo pubblico del portale, lo stesso che il backend usa per costruire
 * client_id e redirect_uri. Mai ricavato dall'header Host della richiesta.
 */
export function getPortalPublicBaseUrl(): string {
  return process.env.PORTAL_PUBLIC_BASE_URL || "http://localhost:3000";
}

/**
 * Il vecchio accesso dei promoter con email e password. Qui decide solo cosa si
 * vede: il blocco vero e' nell'API (portal.py::require_client_password_login).
 * Accetta le stesse grafie che il backend legge come vero.
 */
export function isClientPasswordLoginEnabled(): boolean {
  return ["true", "1", "yes", "on"].includes((process.env.CLIENT_PASSWORD_LOGIN ?? "").toLowerCase());
}

export function isMockApiEnabled(): boolean {
  return process.env.NEXT_PUBLIC_USE_MOCK_API === "true" && process.env.NODE_ENV !== "production";
}
