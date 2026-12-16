/**
 * I messaggi per gli esiti di "Accedi con Mamify".
 *
 * Nell'URL viaggia solo il codice (vedi le costanti in
 * apps/api/app/services/mamify_sso.py): se viaggiasse il testo, un link
 * costruito apposta potrebbe far dire qualsiasi cosa alla pagina di accesso.
 */
const MESSAGES: Record<string, string> = {
  annullato: "Accesso con Mamify annullato.",
  scaduto: "Accesso scaduto o non valido: tocca di nuovo «Accedi con Mamify».",
  troppi_tentativi: "Troppi tentativi in poco tempo. Riprova fra qualche minuto.",
  non_disponibile: "Non riusciamo a completare l'accesso con Mamify. Riprova fra poco.",
  email_non_confermata:
    "La tua email non è ancora confermata su Mamify. Confermala lì, poi torna qui e accedi di nuovo.",
  account_staff: "Questa email non può accedere da qui. Contatta l'assistenza.",
  gia_collegato: "Questa email è già collegata a un altro account Mamify. Contatta l'assistenza.",
  dati_mancanti: "Nel tuo account Mamify mancano email, nome o cognome. Completali su Mamify e riprova.",
  disattivato: "Questo account è disattivato. Contatta l'assistenza.",
};

export function mamifyErrorMessage(code: string | undefined): string | null {
  if (!code) return null;
  return Object.hasOwn(MESSAGES, code) ? MESSAGES[code] : MESSAGES.non_disponibile;
}

export function isMamifyErrorCode(value: unknown): value is string {
  return typeof value === "string" && Object.hasOwn(MESSAGES, value);
}
