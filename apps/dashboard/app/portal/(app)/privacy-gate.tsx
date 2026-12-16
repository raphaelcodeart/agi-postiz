"use client";

import { useState } from "react";
import { Loader2Icon, ShieldCheckIcon } from "lucide-react";
import { PRIVACY_URL, TERMS_URL } from "../_shared/legal";

/**
 * Accettazione di privacy e termini per chi ha l'indirizzo gia' confermato,
 * cioe' chi entra con Mamify. Agli altri il consenso lo chiede l'email di
 * conferma (email-gate.tsx). Il blocco vero e' nell'API, get_verified_portal_user.
 */
export function PortalPrivacyGate({ userName }: { userName: string }) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function accept() {
    setPending(true);
    setError(null);
    try {
      const response = await fetch("/api/portal/backend/privacy/accept", { method: "POST" });
      if (response.ok) {
        // Ricarica piena: il layout e' gia' stato deciso dal server.
        window.location.reload();
        return;
      }
      setError("Non siamo riusciti a salvare. Riprova fra poco.");
    } catch {
      setError("Servizio non raggiungibile. Riprova fra poco.");
    }
    setPending(false);
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="portal-privacy-gate-title"
      className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-[rgba(20,19,26,0.55)] px-4 py-8 backdrop-blur-sm"
    >
      <div className="pa-card w-full max-w-[30rem] px-6 py-8 text-center sm:px-9">
        <div className="mx-auto mb-5 flex size-14 items-center justify-center rounded-full bg-[var(--pa-bg-tint)]">
          <ShieldCheckIcon className="size-6 text-[var(--pa-accent)]" aria-hidden />
        </div>
        <h2 id="portal-privacy-gate-title" className="pa-title text-[1.45rem]">
          Ciao {userName.trim().split(" ")[0]}, un ultimo consenso
        </h2>
        <p className="mt-3 text-[0.95rem] leading-relaxed text-[var(--pa-ink-2)]">
          Per usare il portale devi accettare la{" "}
          <a href={PRIVACY_URL} target="_blank" rel="noreferrer" className="pa-link">
            privacy
          </a>{" "}
          e i{" "}
          <a href={TERMS_URL} target="_blank" rel="noreferrer" className="pa-link">
            termini e condizioni
          </a>
          .
        </p>
        {error && (
          <p role="alert" className="pa-notice pa-notice--error mt-5 text-left">
            {error}
          </p>
        )}
        <button type="button" className="pa-btn mt-6" onClick={accept} disabled={pending}>
          {pending && <Loader2Icon className="size-4 animate-spin" />}
          Accetto e continuo
        </button>
      </div>
    </div>
  );
}
