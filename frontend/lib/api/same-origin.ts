// ============================================================
//  FOREMAN Frontend — lib/api/same-origin.ts
//  Zweck: Herkunftsprüfung für die BFF-Routen (F-020): Anmeldung, Abmeldung und
//         der ganze /api/v1-Proxy. SameSite=Lax hält das Sitzungs-Cookie bei
//         fremden POSTs zurück, deckt aber zweierlei nicht: die Anmeldung braucht
//         kein Cookie (eine fremde Seite könnte den Browser in ein Konto ihrer
//         Wahl anmelden), und bei einer Navigation per GET geht das Cookie mit.
//         Reihenfolge: Sec-Fetch-Site entscheidet, wenn der Browser ihn sendet.
//         Ohne ihn (ältere Browser, HTTP über eine LAN-Adresse) zählt der Host
//         aus Origin gegen den Host-Header, das Schema wird nicht verglichen —
//         ein vorgeschalteter Proxy muss den Host durchreichen (Caddy tut das).
//         Ohne beide Header läuft der Aufruf durch: so schreiben die Werkzeuge
//         unter tools/ mit ihrem Cookie-Jar. Grenze: Ein Browser ohne
//         Sec-Fetch-Site sendet bei einer Navigation per GET auch kein Origin
//         und kommt damit an die schreibenden GET-Routen.
//  Architektur-Einordnung: BFF-Route-Handler (Schicht 1, server-seitig).
// ============================================================
import { NextResponse } from "next/server";

/** Werte von Sec-Fetch-Site, die von der eigenen Oberfläche stammen. */
const EIGENE_HERKUNFT: ReadonlySet<string> = new Set(["same-origin", "none"]);

function hostAus(origin: string): string | null {
  try {
    return new URL(origin).host;
  } catch {
    return null; // auch der Wert "null" aus sandboxed Frames
  }
}

function istFremd(request: Request): boolean {
  const fetchSite = request.headers.get("sec-fetch-site");
  if (fetchSite !== null) {
    return !EIGENE_HERKUNFT.has(fetchSite);
  }
  const origin = request.headers.get("origin");
  if (origin === null) {
    return false;
  }
  const host = request.headers.get("host")?.toLowerCase();
  return host === undefined || hostAus(origin) !== host;
}

/** 403 für Aufrufe fremder Herkunft, sonst `null`. */
export function rejectForeignOrigin(request: Request): NextResponse | null {
  if (!istFremd(request)) {
    return null;
  }
  return NextResponse.json({ detail: "Anfrage von fremder Herkunft abgelehnt" }, { status: 403 });
}
