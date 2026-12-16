import { Suspense } from "react";
import { isClientPasswordLoginEnabled } from "@/lib/env";
import { mamifyErrorMessage } from "@/lib/portal/mamify-errors";
import { PortalAuthShell } from "../auth-shell";
import { PasswordLoginForm } from "./password-login-form";

// CLIENT_PASSWORD_LOGIN si legge a ogni richiesta, non al momento della build.
export const dynamic = "force-dynamic";

/**
 * Accesso dei promoter: un pulsante solo, quello di Mamify, che serve anche a
 * registrarsi. Il vecchio modulo con email e password compare sotto soltanto
 * finche' CLIENT_PASSWORD_LOGIN resta acceso per la transizione.
 */
export default async function PortalLoginPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const one = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value);
  const error = mamifyErrorMessage(one(params.errore));
  const next = one(params.next);
  const href = next ? `/accedi-mamify?next=${encodeURIComponent(next)}` : "/accedi-mamify";

  return (
    <PortalAuthShell
      title="Entra in AGI Post"
      subtitle="Usa il tuo account Mamify: stessa email e stessa password."
      footer={null}
    >
      <div className="grid gap-4">
        {error && (
          <p role="alert" className="pa-notice pa-notice--error">
            {error}
          </p>
        )}
        {/* Un <a> e non un <Link>: il prefetch aprirebbe un tentativo di accesso
            a ogni visualizzazione della pagina. */}
        <a href={href} className="pa-btn no-underline">
          Accedi con Mamify
        </a>
      </div>

      {isClientPasswordLoginEnabled() && (
        <details className="mt-6 border-t border-[var(--pa-line)] pt-5">
          <summary className="cursor-pointer text-center text-[0.88rem] text-[var(--pa-muted)]">
            Entra con la vecchia password
          </summary>
          <div className="mt-5">
            <Suspense>
              <PasswordLoginForm />
            </Suspense>
          </div>
        </details>
      )}
    </PortalAuthShell>
  );
}
