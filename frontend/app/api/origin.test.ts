// ============================================================
//  FOREMAN Frontend — app/api/origin.test.ts
//  Zweck: Anmeldung, Abmeldung und der /api/v1-Proxy lehnen Aufrufe fremder
//         Herkunft ab (403), BEVOR sie das Backend rufen oder ein Cookie
//         anfassen (F-020).
//  Aufbau-Kontroll-Zwillinge: Zu jeder Ablehnung steht im selben Aufbau ein
//         Aufruf von der eigenen Oberfläche, der durchgeht. Ein Handler, der
//         pauschal 403 liefert, bleibt damit nicht grün.
//  Architektur-Einordnung: Quality-Gate (npm test).
// ============================================================
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/headers", () => ({ cookies: vi.fn() }));

vi.mock("@/lib/auth/session", () => ({
  SESSION_COOKIE: "foreman_token",
  SESSION_MAX_AGE: 3600,
  backendUrl: () => "http://backend",
  fetchCurrentUser: vi.fn(),
  getCurrentUser: vi.fn(),
  getSessionToken: vi.fn(),
}));

import { cookies } from "next/headers";
import type { CurrentUser } from "@/lib/api/contracts";
import { rejectForeignOrigin } from "@/lib/api/same-origin";
import { fetchCurrentUser, getSessionToken } from "@/lib/auth/session";
import { DELETE as logout, POST as login } from "./session/route";
import * as proxy from "./v1/[...path]/route";

const USER: CurrentUser = {
  id: 7,
  email: "diagnose@example.com",
  role: "worker",
  assigned_line_ids: [],
  assigned_machine_ids: [],
};

const HOST = "www.foreman.test";
const EIGEN = { host: HOST, origin: `https://${HOST}`, "sec-fetch-site": "same-origin" };
const FREMD = { host: HOST, origin: "https://boese.test", "sec-fetch-site": "cross-site" };

function anfrage(headers: Record<string, string>, method = "POST", body?: string): Request {
  return new Request(`http://${HOST}/api`, { method, headers, body });
}

const store = { set: vi.fn(), delete: vi.fn(), get: vi.fn() };
const backend = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.mocked(cookies).mockResolvedValue(store as unknown as Awaited<ReturnType<typeof cookies>>);
  vi.mocked(fetchCurrentUser).mockResolvedValue(USER);
  vi.mocked(getSessionToken).mockResolvedValue("JWT");
  backend.mockImplementation(async () =>
    Response.json({ access_token: "JWT", token_type: "bearer" }),
  );
  vi.stubGlobal("fetch", backend);
});

describe("rejectForeignOrigin", () => {
  it.each([
    ["Sec-Fetch-Site same-origin", { "sec-fetch-site": "same-origin" }],
    ["Sec-Fetch-Site none", { "sec-fetch-site": "none" }],
    ["Origin gleich Host", { host: HOST, origin: `https://${HOST}` }],
    ["Origin gleich Host mit Port", { host: "halle.local:3000", origin: "http://halle.local:3000" }],
    ["Host in Großschreibung", { host: "WWW.Foreman.test", origin: `https://${HOST}` }],
    ["ohne beide Header (Werkzeug)", {}],
  ])("lässt durch: %s", (_name, headers) => {
    expect(rejectForeignOrigin(anfrage(headers as Record<string, string>))).toBeNull();
  });

  it.each([
    ["Sec-Fetch-Site cross-site", { "sec-fetch-site": "cross-site" }],
    ["Sec-Fetch-Site same-site (Nachbar-Subdomain)", { "sec-fetch-site": "same-site" }],
    ["Sec-Fetch-Site schlägt passenden Origin", { ...EIGEN, "sec-fetch-site": "cross-site" }],
    ["fremder Origin ohne Sec-Fetch-Site", { host: HOST, origin: "https://boese.test" }],
    ["anderer Port", { host: "halle.local:3000", origin: "http://halle.local:4000" }],
    ["Origin null", { host: HOST, origin: "null" }],
    ["Origin ohne Host", { origin: `https://${HOST}` }],
  ])("lehnt ab: %s", (_name, headers) => {
    expect(rejectForeignOrigin(anfrage(headers as Record<string, string>))?.status).toBe(403);
  });
});

describe("POST /api/session", () => {
  // Formular-Trick: text/plain, das als JSON durchgeht.
  const body = JSON.stringify({ email: USER.email, password: "x" });
  const alsText = { "content-type": "text/plain" };

  it("meldet nicht an, wenn die Anfrage von fremder Seite kommt", async () => {
    const antwort = await login(anfrage({ ...FREMD, ...alsText }, "POST", body));
    expect(antwort.status).toBe(403);
    expect(backend).not.toHaveBeenCalled();
    expect(store.set).not.toHaveBeenCalled();
  });

  it("meldet an, wenn die Anfrage von der eigenen Oberfläche kommt", async () => {
    const antwort = await login(anfrage({ ...EIGEN, ...alsText }, "POST", body));
    expect(antwort.status).toBe(200);
    expect(store.set).toHaveBeenCalledOnce();
  });
});

describe("DELETE /api/session", () => {
  it("meldet von fremder Seite nicht ab", async () => {
    const antwort = await logout(anfrage(FREMD, "DELETE"));
    expect(antwort.status).toBe(403);
    expect(store.delete).not.toHaveBeenCalled();
  });

  it("meldet von der eigenen Oberfläche ab", async () => {
    const antwort = await logout(anfrage(EIGEN, "DELETE"));
    expect(antwort.status).toBe(200);
    expect(store.delete).toHaveBeenCalledOnce();
  });
});

describe("BFF-Proxy /api/v1", () => {
  const context = { params: Promise.resolve({ path: ["worker_notes"] }) };

  // GET gehört dazu: substrate/smoke und topology schreiben beim Abruf.
  it.each(["GET", "POST", "PATCH", "DELETE"] as const)(
    "%s von fremder Seite erreicht das Backend nicht",
    async (method) => {
      const antwort = await proxy[method](anfrage(FREMD, method), context);
      expect(antwort.status).toBe(403);
      expect(backend).not.toHaveBeenCalled();
    },
  );

  it.each(["GET", "POST", "PATCH", "DELETE"] as const)(
    "%s von der eigenen Oberfläche wird weitergereicht",
    async (method) => {
      const antwort = await proxy[method](anfrage(EIGEN, method), context);
      expect(antwort.status).toBe(200);
      expect(backend).toHaveBeenCalledOnce();
    },
  );
});
