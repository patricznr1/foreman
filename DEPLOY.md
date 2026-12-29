<!--
============================================================
 FOREMAN — DEPLOY.md
 Zweck: Schritt-für-Schritt-Provisionierung von FOREMAN auf Railway — Etappe 1
        (Backend, TimescaleDB, Frontend), Etappe 2 (Substrat, §7) und Etappe 3
        (Live-Worker, §8). Für einen Menschen folgbar. Kein Secret im Repo.
 Architektur-Einordnung: Betrieb (Railway, Schicht 0). Ergänzt railway.toml
        (Backend), frontend/railway.toml (Frontend) und railway.worker.toml
        (Live-Worker) um das, was config-as-code NICHT kann: Service-Anlage,
        Variablen/Secrets, Service-Referenzen, eigene Domain.
============================================================
-->

# FOREMAN auf Railway — Deploy-Anleitung

**Stand:** 2026-12-29 · Diese Anleitung beschreibt den Weg über Railway. Die Vorführinstanz
unter **https://www.foreman-demo.de** läuft nicht dort, sondern auf einem eigenen Server:

> **Betrieb auf dem eigenen Server:** `deploy/README.md` — Aufbau mit Docker Compose,
> Übernahme der Datenbank von Railway, Sicherung und Wiederherstellung.

**Ziel von Etappe 1:** FOREMAN **Backend + TimescaleDB + Frontend** online und
vorführbar. Das Gedächtnis-Substrat (NEXUS) ist seit **Etappe 2** angebunden (§7,
gemessen am 03.09.2026); für eine Erstinstallation darf `SUBSTRATE_BASE_URL` leer
bleiben (Fallback), bis §7 durch ist. Die LLM-Reasoner laufen über die
**Anthropic-Cloud** (`cloud_only`, kein Ollama im Container).

> **Warum vier Services statt eines `railway.toml` mit vier Blöcken?**
> Railways config-as-code (`railway.toml`) ist **single-service** (nur `build`/
> `deploy`) und verwaltet **keine** Variablen. Darum:
> - `railway.toml` (Repo-Root) konfiguriert den **Backend**-Service,
> - `frontend/railway.toml` den **Frontend**-Service,
> - `railway.worker.toml` den **Live-Worker**-Service (§8.3),
> - **TimescaleDB**, alle **Variablen/Secrets** und die **DATABASE_URL-Referenz**
>   stehen hier in dieser Anleitung (manuelle Provisionierung).

---

## 0. Vorbedingungen

- Railway-Account + ein Workspace.
- Dieses Repo bei GitHub (Railway baut bevorzugt aus dem GitHub-Repo) **oder** die
  Railway-CLI (`railway up`) für direkten Upload.
- Werkzeug zum Erzeugen von Secrets: `openssl` (für `openssl rand -hex 32`).
- Ein **Anthropic-API-Key** (für die Cloud-Reasoner).

**Reihenfolge (wichtig):** TimescaleDB → Backend → Frontend. Das Frontend braucht
beim Build die öffentliche Backend-URL (WebSocket), das Backend braucht zur Laufzeit
die DB.

> **Secrets:** Niemals ins Repo. Alle Schlüssel werden als **Railway-Variablen**
> gesetzt. Platzhalter stehen in `.env.example`.

---

## 1. Service: TimescaleDB

1. **Neuen Service** im Projekt anlegen → **Deploy from Docker Image**:
   ```
   timescale/timescaledb-ha:pg16
   ```
   (Standard-Postgres reicht **nicht** — FOREMAN braucht TimescaleDB-Hypertables +
   pgvector. Siehe `docker-compose.yml` / Research §5.)
2. **Service-Name:** `timescaledb` (auf diesen Namen beziehen sich die Referenzen unten).
3. **Variablen** des Service setzen:
   | Variable | Wert |
   | --- | --- |
   | `POSTGRES_USER` | `foreman` |
   | `POSTGRES_PASSWORD` | `openssl rand -hex 32` (oder eigenes starkes Passwort) |
   | `POSTGRES_DB` | `foreman` |
4. **Volume** anhängen, Mount-Pfad:
   ```
   /var/lib/postgresql/data
   ```
   (spiegelt `docker-compose.yml`). Sollte die Persistenz beim `-ha`-Image nicht
   greifen, den vom Image genutzten `PGDATA`-Pfad prüfen und das Volume dorthin mounten.
5. **postgres.conf-Tuning (optional):** Für die Demo genügt der Railway-Default.
   Das getunte `postgres.conf` aus dem Repo ist optional; bei Bedarf als zusätzlichen
   Config-Layer einspielen (für Etappe 1 nicht nötig).

Warten, bis der DB-Service **läuft**.

---

## 2. Service: Backend (FOREMAN-API)

1. **Neuen Service** aus **diesem GitHub-Repo** anlegen.
   - **Root Directory:** `/` (Repo-Root).
   - Railway findet `Dockerfile` + `railway.toml` automatisch
     (Builder = `DOCKERFILE`, Start-Command + Healthcheck stehen darin).
2. **Service-Name:** `backend`.
3. **Variablen** setzen (Secrets via `openssl rand -hex 32`):

   **App / Auth**
   | Variable | Wert |
   | --- | --- |
   | `ENVIRONMENT` | `production` — **Pflicht**, ohne Vorgabewert; fehlt sie, bricht der Start ab |
   | `JWT_SECRET` | `openssl rand -hex 32` — **Pflicht** (≥ 32 Byte), sonst bricht der Start ab |

   > Im `production`-Modus erzwingt FOREMAN ein sicheres `JWT_SECRET`
   > (`require_secure_secrets()` beim Start). Default/zu kurz ⇒ **kein Boot**.

   **Datenbank** — Referenz auf den TimescaleDB-Service. **`+asyncpg` ist Pflicht**
   (FOREMAN reicht die URL unverändert an den asyncpg-Treiber; Railway liefert es
   nicht automatisch):
   | Variable | Wert |
   | --- | --- |
   | `DATABASE_URL` | `postgresql+asyncpg://${{timescaledb.POSTGRES_USER}}:${{timescaledb.POSTGRES_PASSWORD}}@${{timescaledb.RAILWAY_PRIVATE_DOMAIN}}:5432/${{timescaledb.POSTGRES_DB}}` |

   > `${{timescaledb.*}}` ist Railways **Referenz-Syntax** — passt den Service-Namen
   > an, falls du den DB-Service anders genannt hast. Intern `http`/Klartext-Port
   > ist ok (Wireguard-verschlüsselt).

   **Pseudonymisierung** (HMAC; fehlt der Schlüssel, schlägt der Pseudonymizer fehl):
   | Variable | Wert |
   | --- | --- |
   | `FOREMAN_PSEUDO_KEY_VERSION` | `v1` |
   | `FOREMAN_PSEUDO_KEY_VERSIONS` | `v1` |
   | `FOREMAN_PSEUDO_KEY_v1` | `openssl rand -hex 32` (32-Byte-**Hex**) |
   | `FOREMAN_PSEUDO_TENANT` | `default` |

   **MCP-Server** (Fail-Closed; leer/zu kurz ⇒ weist alles ab):
   | Variable | Wert |
   | --- | --- |
   | `FOREMAN_MCP_TOKEN` | `openssl rand -hex 32` (≥ 32 Byte) |

   **LLM (Cloud, Anthropic)**:
   | Variable | Wert |
   | --- | --- |
   | `FOREMAN_LLM_PRIORITY` | `cloud_only` |
   | `FOREMAN_LLM_CLOUD_MODEL` | `anthropic/claude-sonnet-5` |
   | `FOREMAN_LLM_CLOUD_API_KEY` | `<dein Anthropic-API-Key>` |
   | `FOREMAN_LLM_RATE_LIMIT_REFILL_PER_S` | Default `1.0` — **für öffentlich erreichbare Instanzen deutlich senken**, siehe §5 |
   | `FOREMAN_LLM_RATE_LIMIT_CAPACITY` | Default `60` (Startguthaben des Token-Buckets) |
   | `FOREMAN_LLM_MAX_TOKENS` | `4096` — deckelt die Antwortlänge je Aufruf. Das ist der Wert, den LiteLLM für Anthropic ohnehin einsetzt, wenn nichts gesetzt ist; explizit gesetzt ist er sichtbar und steuerbar. **Nicht kleiner wählen, ohne es zu messen** — eine abgeschnittene Erklärung ist schlechter als eine teurere |

   > **Der Verbrauch wird hier gedeckelt, nicht erst im Betrieb.** Der Token-Bucket wirkt
   > **pro Backend, nicht pro Nutzer** — bei einer öffentlich erreichbaren Instanz kann ein
   > einzelner Besucher damit das Kontingent für alle aufbrauchen. Wer so betreibt, setzt
   > die Drossel **jetzt** und nicht nachträglich (§5).

   **Embeddings (F-SEM — in Etappe 1 optional/degradiert)**:
   | Variable | Wert |
   | --- | --- |
   | `FOREMAN_EMBED_PRIORITY` | `st_only` |

   > Ohne Ollama greift der sentence-transformers-Pfad — seit dem 28.08.2026 mit
   > `Snowflake/snowflake-arctic-embed-l-v2.0` (Code-Default, `embeddings/config.py`),
   > das ins Backend-Image vorgeladen ist (`Dockerfile`, `HF_HOME=/opt/hf-cache`).
   > `st_only` spart den toten Ollama-Versuch. `FOREMAN_EMBED_ST_MODEL` **nicht**
   > auf ein anderes Modell setzen, ohne den Archiv-Cutoff neu zu erheben — er ist
   > auf dieses Modell kalibriert (GROUND_TRUTH §15). Dauerlast später über Ollama/GPU.

   **Substrat (NEXUS) — Etappe 2, LEER lassen**:
   | Variable | Wert |
   | --- | --- |
   | `SUBSTRATE_BASE_URL` | *(leer)* |

4. **Migrationen:** laufen **automatisch beim Start** (`alembic upgrade head` im
   `startCommand` der `railway.toml`, vor `uvicorn`). Kein separater Schritt nötig.
5. **Öffentliche Domain** generieren (Service → Settings → Networking → *Generate
   Domain*). Diese URL brauchst du gleich fürs Frontend.
6. **Verifizieren:** `https://<backend-domain>/readyz` → `{"status":"ready",...}`.
   Diese Sonde antwortet nur, wenn die Datenbank erreichbar ist — sie ist deshalb der
   aussagekräftige Test. `/health` sagt lediglich, dass der Prozess lebt.

---

## 3. Service: Frontend (Next.js-BFF)

1. **Neuen Service** aus **demselben GitHub-Repo** anlegen.
   - **Root Directory:** `frontend`.
   - Railway findet `frontend/Dockerfile` + `frontend/railway.toml`.
2. **Service-Name:** `frontend`.
3. **Variablen** setzen:

   | Variable | Wert | Wirkung |
   | --- | --- | --- |
   | `FOREMAN_API_URL` | `http://${{backend.RAILWAY_PRIVATE_DOMAIN}}:${{backend.PORT}}` | **server-seitig** (BFF-Proxy, `/me`, ws-ticket). **Intern** über Private Networking, `http` (verschlüsselt). | **Pflicht:** ohne sie bricht der Frontend-Start ab (`instrumentation.ts`), statt eine Adresse zu raten. |
   | `NEXT_PUBLIC_FOREMAN_WS_URL` | `wss://${{backend.RAILWAY_PUBLIC_DOMAIN}}/api/v1/ws` | **Browser** (Live-WebSocket). **Öffentlich** `wss://`. |

   > **`NEXT_PUBLIC_*` wird zur BUILD-ZEIT ins Bundle gebacken.** Diese Variable
   > **vor dem ersten FE-Build** setzen — sonst bleibt die Übersicht auf dem
   > HTTP-Erstbild (kein Live-Strom). Änderst du sie später, **neu bauen**.
   > Der Backend-Service muss seine öffentliche Domain bereits haben (Schritt 2.5),
   > damit `${{backend.RAILWAY_PUBLIC_DOMAIN}}` auflöst.

   > **Warum WS öffentlich, BFF intern?** Der HTTP-BFF-Proxy reicht **kein**
   > WebSocket-Upgrade weiter — der Browser verbindet den WS daher direkt gegen die
   > öffentliche Backend-Domain (`wss://`). Die HTTP-Calls laufen server-seitig
   > intern (kein CORS, Token bleibt im httpOnly-Cookie).

4. **Öffentliche Domain** generieren → das ist die FOREMAN-URL für den Browser.
5. **Verifizieren:** `https://<frontend-domain>/login` lädt die Login-Maske.

### 3.4a Eigene Domain (Beispiel: `foreman-demo.de`)

Der Aufbau für eine eigene Domain an einem Railway-Deployment, am Beispiel der Demo-Domain
(auf dem eigenen Server macht das Caddy, `deploy/README.md` §2). Railway
kennt nur **CNAME**-Ziele, keine festen IP-Adressen — das bestimmt den Aufbau:

1. **Bei Railway:** Frontend-Service → Settings → Networking → *Custom Domain*, oder
   per CLI `railway domain www.foreman-demo.de -s frontend --json`. Die Antwort nennt
   das CNAME-Ziel (`<kennung>.up.railway.app`) und einen Verify-Token.
2. **Beim DNS-Anbieter (Ionos)** zwei Records für `www`: `CNAME www → <kennung>.up.railway.app`
   und `TXT _railway-verify.www → railway-verify=<token>`. Beide sind Pflicht; ohne
   den TXT bleibt die Domain unverifiziert und antwortet mit 404.
3. **Der nackte Name** (`foreman-demo.de`) bekommt bei Ionos **keinen** CNAME — Ionos
   lässt ihn auf `@` nicht zu, und Railway bietet dort weder ALIAS noch A-Record.
   Stattdessen eine Ionos-**Domain-Weiterleitung** (Verwendungsart anpassen →
   Domain-Weiterleitung → beliebige URL `https://www.foreman-demo.de`, HTTP-Redirect,
   Option „auch für www" **aus**). Die Weiterleitung läuft über `http://`; über
   `https://` bräuchte der nackte Name ein bei Ionos zugewiesenes Zertifikat, das
   dort kostenpflichtig ist — **bewusst nicht gekauft.** Die gedruckte Adresse ist
   deshalb überall `www.foreman-demo.de`; der nackte Name bleibt der
   Bequemlichkeitsweg für Leute, die ihn eintippen (Browser fallen bei
   fehlgeschlagenem `https://` auf `http://` zurück und landen über die
   Weiterleitung bei `www`).
4. **Warten,** bis Railway die Domain verifiziert und das Zertifikat ausgestellt hat
   (Minuten bis eine Stunde; bis dahin antwortet `https://www.…` mit einem
   TLS-Alert). Dann `https://www.foreman-demo.de/login` prüfen.

**Was der Wechsel im Code NICHT braucht** (geprüft 07.09.2026): Das Session-Cookie
trägt kein `domain`-Attribut, die CSP-Regel `connect-src` führt weiter nur die
Backend-Domain für den WebSocket, der Healthcheck spricht den Container direkt an,
und das Backend prüft weder Host noch Origin. Einzige bewusste Entscheidung: Der
HSTS-Header mit `includeSubDomains; preload` bindet unter der eigenen Domain erstmals
alle Unterdomänen — belassen, solange die Domain nur die Demo trägt, und **nicht**
bei hstspreload.org einreichen (security/findings.yaml, F-012).

---

## 4. Einmal-Schritt: Park-Seed (Demo-Daten)

Die Migrationen legen nur das **Schema** an — die Demo-Daten (Twin-Park
„Montagelinie 1": 12 Maschinen, Readings, Alarme) werden **einmalig separat**
geseedet (NICHT bei jedem Boot):

```bash
# Aus dem Backend-Service-Kontext (zieht dessen DATABASE_URL):
railway run --service backend python -m foreman.adapters.simulation.park --mode backfill
```

Alternativ ein einmaliges One-off im Railway-Dashboard mit demselben Befehl.

---

## 5. Demo-Nutzer anlegen + Durchklick

Konten legt der Betreiber an — es gibt keinen HTTP-Pfad dafür (§4). Der Befehl
läuft im Backend-Container (Railway: One-off im Dashboard oder `railway run`):

```bash
# Manager-Konto anlegen (Rolle: worker | shift_lead | technician | manager):
python -m foreman.db.provisioning --email chef@foreman.de --role manager
```

> Das Passwort wird interaktiv abgefragt. In nicht-interaktiven Umgebungen
> (One-off-Job, CI) stattdessen `FOREMAN_SEED_PASSWORD` setzen — nie als
> Kommandozeilen-Argument übergeben (Shell-Historie, Prozessliste).
> `EmailStr` lehnt reservierte TLDs wie `.local` ab → eine echte TLD (`.de`) nutzen.

Dann im Browser `https://<frontend-domain>/login` → Manager landet auf `/overview`
(Cockpit). Weitere Rollen (worker/shift_lead/technician) bei Bedarf mit demselben
Befehl anlegen.

### Die öffentliche Demo-Instanz

Die Showcase-Instanz läuft unter `https://www.foreman-demo.de` (`deploy/README.md`). Für sie ist ein
Manager-Konto **bewusst geteilt** — die Zugangsdaten stehen im
[README](README.md#try-it-live) und sind kein Versehen. Manager ist dort die
richtige Wahl, weil dieses Profil laut §21.18 das Vorführprofil ist: Es erreicht jede
Sicht und darf die Reasoner anstoßen, ohne dass ein Besucher das Konto wechseln muss.

Wer FOREMAN so betreibt, sollte zwei Dinge bedenken:

- **Verbrauch drosseln.** Die Reasoner rufen ein Sprachmodell, und der Token-Bucket
  wirkt **pro Backend, nicht pro Nutzer** — ein einzelner Besucher kann also das
  Kontingent für alle aufbrauchen. Für öffentlichen Betrieb die Backend-Variable
  `FOREMAN_LLM_RATE_LIMIT_REFILL_PER_S` deutlich senken (z. B. `0.05` ≈ 3 Analysen/Minute)
  und `FOREMAN_LLM_MAX_TOKENS` explizit auf `4096` setzen — den Wert, der ohnehin gilt,
  aber dann sichtbar. Die Drossel gehört an die **Frequenz**, nicht an die Antwortlänge:
  kürzere Antworten sparen wenig und beschädigen die Erklärqualität.
  Zusätzlich gehört ein Ausgabelimit beim
  Modellanbieter selbst gesetzt — das ist die einzige Bremse, die auch dann greift,
  wenn in der Anwendung etwas schiefgeht.
- **Eingaben sind öffentlich.** Alles, was Besucher erfassen, steht allen anderen zur
  Verfügung und bleibt in der Datenbank. Die NER-Maskierung der Notiz-Freitexte (§8) ist
  ein Sicherheitsnetz, keine Garantie — der Hinweis „keine echten Personendaten eingeben"
  gehört sichtbar an den Zugang.

---

## 6. Verifikations-Checkliste

- [ ] `GET https://<backend-domain>/readyz` → `200 {"status":"ready"}` (Datenbank erreichbar)
- [ ] `GET https://<backend-domain>/health` → `200 {"status":"ok"}` (Prozess lebt)
- [ ] DB-Migrationen durchgelaufen (Backend-Logs: `alembic upgrade head` ohne Fehler)
- [ ] Park-Seed gelaufen (Maschinen/Readings/Alarme vorhanden)
- [ ] Login → `GET /api/v1/me` → `200` (Rolle = manager)
- [ ] `/overview` zeigt echte Maschinenzustände
- [ ] Live-Updates kommen (nur wenn `NEXT_PUBLIC_FOREMAN_WS_URL` zur Build-Zeit gesetzt war)

---

## 7. Etappe 2 — Substrat (NEXUS) anbinden *(ausgerollt; §7.1 ist gemessen)*

Eine Erstinstallation läuft zunächst **ohne** Gedächtnis-Substrat (Etappe 1). Etappe 2
hängt es sauber dazu — für die Vorführinstanz ist das geschehen, der Betriebsablauf
in §7.1 stammt aus der Messung vom 03.09.2026:

- **Eigener Mandant `substrate-foreman`** auf der NEXUS-Instanz, mit eigenem Token und nur
  Industrie-Inhalten. Die Trennung von anderen Klienten derselben Instanz trägt der
  Mandant, nicht eine eigene Instanz.
- **Adapter-Fassade** in der NEXUS (`/api/substrate/*`), die FOREMANs generische 5
  Endpunkte (`/remember`, `/recall`, `/reason`, `/drift_status`, `/reflect`) auf die echten
  NEXUS-Operationen übersetzt (HTTP-Methoden, SPARQL-Semantik, Auth-Schema).
- Anschließend `SUBSTRATE_BASE_URL` + `SUBSTRATE_TOKEN` setzen — **an beiden Diensten,
  die den Token tragen: `backend` und `live-worker`.** Gleiches Abbild, getrennte
  Variablensätze; config-as-code verwaltet keine Env-Vars, es gibt keinen Automatismus,
  der den Worker mitnimmt. Die H-Sektion/Gedächtnis verlässt den Fallback. Auf dem
  eigenen Server stehen beide Werte getrennt: die Adresse in `deploy/konfig/`, der Token
  in den Geheimnisdateien (`deploy/README.md` §3).

### 7.1 Token-Rotation — Ablauf (gemessen am 03.09.2026, Register C-118/C-119)

Der Token wird **beim Prozessstart** gelesen (`get_settings()` ist `lru_cache`-gepuffert,
`src/foreman/config.py:203`) und beim Bau des Klienten in den `Authorization`-Kopf
eingefroren (`substrate/client.py:83`). **Die Variable zu setzen bewirkt allein nichts** —
erst der Neustart. Bei Railway löst eine Variablenänderung das Ausrollen aus; das
Ausrollen *ist* der Neustart. Auf dem eigenen Server ist es
`docker compose up -d --force-recreate backend live-worker` (`deploy/README.md` §7) — die
Schritte unten gelten dort ebenso, mit `fc logs backend` statt des Railway-Deploy-Logs.

1. **Zuerst die Gegenstelle** (NEXUS) dreht und startet neu — von Hand. Keine Sitzung
   fasst den Wert an, und er geht über keine Leitung; eine Freigabe, die eine Sitzung
   über eine Peer-Leitung weiterreicht, ist dort keine.
2. **Dann `SUBSTRATE_TOKEN` am `backend`** setzen → Railway rollt aus. Beim Start läuft der
   Rauchtest von selbst (`main.py`: `remember` → `recall` unter `foreman-smoke`).
3. **Dann `SUBSTRATE_TOKEN` am `live-worker`** setzen → ebenfalls Neustart. Vorher
   nachsehen, ob die Variable dort überhaupt steht: Am 03.09.2026 fehlte sie — der
   Worker hatte nie Zugang, und weil sein Erzeuger keine diskreten Ereignisse liefert,
   fiel es nie auf. Ein fehlender Token baut einen Klienten ohne `Authorization`-Kopf
   (`client.py:115`); jeder Aufruf liefe still in 401 und sähe später aus wie „das
   Gedächtnis hat nichts gefunden".
4. **Nachweis lesen, nicht anstoßen:** Railway-Deploy-Log des Backends, Zeile
   `Substrat-Smoke beim Start: ok=True`. Die HTTP-Route `GET /api/v1/substrate/smoke`
   braucht ein Login und ist dafür nicht nötig.
5. **Gegenprobe bei der Gegenstelle:** in `retrieval_logs` (Recall) und im Laufzeit-Log
   ihres Dienstes (`Substrate-remember: namespace=foreman entry=<ref>`) — beides sofort.
   **Nicht sofort** in `memory_entries`: `remember` schreibt nur in den Working-Tier
   (Redis). Der Leichtschlaf der Gegenstelle läuft alle 15 Minuten je Nutzer mit
   Bestand im Working-Tier (Prüfung alle 5 Minuten), befördert nach Postgres und stößt
   die Wissensgraph-Nachführung der Charge an; das Nachtfenster 02:00–05:00 UTC fährt
   den vollen Zyklus (Destillation, Pruning, Ontologie) — Auskunft der Gegenstelle aus
   Scheduler und Log, 04.09.2026. Also: `memory_entries` und Graph binnen etwa 15
   Minuten. Wer früher nachsieht und nichts findet, hat kein Problem entdeckt, sondern
   zu früh geschaut. **Und eine byte-gleiche Wiederholung eines früheren Spiegels
   erscheint dort nie** — der Plastic-Store der Gegenstelle verwirft Hash-Dubletten
   still samt Metadaten (ihr C-194; unser C-124). Ein
   `POST /api/substrate/consolidate` zöge die Schlafphase vor, greift aber in den
   Bestand ein, den eine laufende Messreihe vergleicht: nur auf Entscheidung.
6. Danach `python -m foreman.substrate.backfill` **nur, wenn** im Fenster Zeilen mit
   `substrate_ref IS NULL` entstanden sind (Trockenlauf zuerst). Zählerstände lesen —
   `amain` liefert unbedingt 0, der Rückgabewert belegt nichts.

**Fenster:** Die beiden Neustarts liegen **hintereinander**, das Fenster ist die Summe:
NEXUS 50,8 s + FOREMAN 2 min 05 s = **4 min 04 s**. Mit vier bis fünf Minuten planen.

**Im Fenster nicht starten:** `foreman.substrate.aufraeumen` und `foreman.substrate.nachtrag`
(beide buchen einen 404 beim Löschen als erledigt, und 404 liegt in der Codomäne des
Vermittlers — ob er im Neustartfenster kommt, ist nicht gemessen) sowie
`foreman.substrate.backfill` (eingefrorener Token für die gesamte Laufzeit).

**Was das Fenster kostet:** Lesen degradiert — Ketten und Empfehlungen entstehen ohne
historischen Kontext, kein Abbruch. Schreiben landet lokal mit `substrate_ref=NULL` und
wird nachgeholt. Seit PR #160 tragen auch Ereigniskette und Empfehlung ihre
Entstehungszeit, ein späteres Nachholen verschiebt sie nicht mehr. `/metrics` steht nach
dem Ausrollen auf 0 — vorher abziehen, wenn Zahlen gebraucht werden.

---

## 8. Etappe 3 — Live-Daten-Stream-Worker (scharf schalten)

**Ziel:** Das Dashboard **lebt** — neue Readings ticken fortlaufend mit **aktuellen
Zeitstempeln** rein, statt dass die 21-Tage-Historie altert. Der Worker setzt den
Generator am **Ende der Backfill-Historie** an und schreibt mit Wall-Clock-Stempeln
weiter (Details/Architektur: GROUND_TRUTH §12.6). Er nutzt den **unveränderten**
Schreibpfad (COPY + NOTIFY/WS-Push) — kein zweiter Weg.

> ⚠️ **Sicherheit — Reihenfolge beachten.** Ein fehlerhafter Dauer-Schreiber auf der
> öffentlichen Live-DB ist ein Risiko. Erst der **Trockenlauf** (`--max-ticks`), Blick
> drauf, **dann** scharf (unbegrenzt). Code + Tests sind autonom gegen eine Test-DB
> verifiziert; das Scharfschalten auf Railway ist ein **bewusster manueller Schritt**.

### 8.1 Vorbedingung: Historie an „jetzt" verankern

Der Worker setzt am letzten Reading-Stempel an. Liegt der weit zurück, gibt es zwei
Wege, den Strom **ohne Aufhol-Sturm** an „jetzt" zu bringen:

**Weg A — kleine Lücke akzeptieren (nicht-destruktiv, Default):** Den Worker mit
`--max-catchup-ticks N` starten. Liegt das Historien-Ende mehr als `N` Ticks zurück,
kappt der Worker den Anker auf „jetzt − interval" (bewusste, **geloggte** Lücke statt
Boot-Storm). Die Historie bleibt **unangetastet** — der saubere Default.

**Weg B — frisches Re-Seed auf „jetzt" (destruktiv):** Den Park-Backfill mit
`--anchor-now` neu erzeugen.

> ⚠️ **`--anchor-now` ist ein *additives* Backfill, kein In-Place-Verschieben.** Es
> schreibt eine komplette neue 21-Tage-Historie mit auf „jetzt" verschobenen Stempeln.
> Auf einer **bereits geseedeten** DB entstehen dadurch **Doppeldaten** (alte + neue
> Readings mit überlappenden Stempeln) — der `readings`-Schreibpfad hat **kein**
> Truncate/Upsert. `--anchor-now` ist nur für eine **frische** DB gedacht, **oder**
> nach explizitem Leeren der Daten-Ebene (Topologie + `users` + `audit_logs` bleiben;
> `reasoner_explanations` hängt per FK an `alarms`):
>
> ```sql
> TRUNCATE readings, alarms, production_runs, maintenance_events, worker_notes,
>          reasoner_explanations, failure_predictions, failure_recommendations,
>          drift_profiles RESTART IDENTITY;
> ```
>
> Netz vor dem Truncate: `readings` ist eine TimescaleDB-Hypertable — `pg_dump -t
> readings` sichert sie **nicht** (nur die leere Parent-Hülle). Stattdessen eine
> Plain-Table-Kopie: `CREATE TABLE readings_preseed_backup AS SELECT * FROM readings;`
> (nach grünem Re-Seed wieder droppen).

```bash
# NUR auf frischer / frisch geleerter DB — sonst Doppeldaten. railway ssh (Container),
# nicht railway run (lokal): die Live-DB ist nur über Private Networking erreichbar.
railway ssh --service backend python -m foreman.adapters.simulation.park --mode backfill --anchor-now
```

### 8.2 Trockenlauf (Blick drauf, NICHT scharf)

```bash
# Begrenzter Lauf gegen die Live-DB: schreibt nur N Ticks, dann Ende.
# railway ssh (im Container) statt railway run (lokal) — railway.internal ist
# lokal nicht erreichbar; die Live-DB nur über Private Networking im Container.
railway ssh --service backend python -m foreman.adapters.simulation.live_worker --max-ticks 5 --interval-seconds 10
```

Prüfen: kommen Readings mit **aktuellen** Zeitstempeln rein (`max(time)` ≈ jetzt), ohne
Doppel (`count(*) = count(DISTINCT (data_point_id, time))`), und feuert das Dashboard-
Live-Update (`/overview` → `stream.active = true`)? Erst wenn das passt → 8.3.

### 8.3 Eigener Worker-Service (Dauerlauf)

Der Worker ist ein **eigener Railway-Service** auf demselben Repo/Image wie das
Backend — nur mit anderem Start-Command. **Kein** `alembic`, **kein** Healthcheck.

> ⚠️ **Das Root-`railway.toml` ist Backend-only** (`startCommand` = `alembic` +
> `uvicorn`, Healthcheck `/readyz`) und **config-as-code überschreibt** Dashboard-/
> API-Settings. Ein Worker mit Root-Directory = Repo-Root würde damit als **zweiter
> uvicorn** starten. Lösung: Der Worker-Service zeigt via **„Config-as-code file"**
> (Service-Settings; GraphQL-Feld `railwayConfigFile`) auf **`/railway.worker.toml`**
> (Start-Command `live_worker`, kein Healthcheck, Restart `ON_FAILURE`).

1. **New Service** — GitHub-Repo `foreman` **oder** „Empty Service" + `railway up`-Upload.
2. **Config-as-code file** = `/railway.worker.toml` setzen (Service-Setting). Der
   Start-Command kommt aus dieser Datei — die CLI (`railway add`/`up`) kann den
   Start-Command **nicht** direkt setzen, daher config-as-code statt Dashboard-Override.
3. **Variables** (wie Backend): `DATABASE_URL` als **Service-Referenz** auf den
   TimescaleDB-Service (`postgresql+asyncpg://${{timescaledb.POSTGRES_USER}}:…`, mit
   `+asyncpg`); `FOREMAN_PSEUDO_KEY_VERSION`/`_VERSIONS` = `v1`; `FOREMAN_PSEUDO_KEY_v1`
   am besten als **Cross-Service-Referenz** `${{backend.FOREMAN_PSEUDO_KEY_v1}}` (kein
   Secret-Kopieren, konsistente Pseudonyme). Substrat optional (`SUBSTRATE_*`, sonst
   Fallback) — der Produzent schreibt nur Readings. `JWT_SECRET` braucht der Worker
   **nicht** (er ruft `require_secure_secrets()` nie).
4. **Healthcheck**: keiner. **Restart Policy**: `ON_FAILURE` — bei Absturz/Stop
   startet Railway neu; der Worker liest den Anker **frisch aus der DB** und setzt
   ohne Doppeln/Lücke fort (neustart-fest, GROUND_TRUTH §12.6).
5. **Genau EINE** Worker-Instanz laufen lassen (`numReplicas = 1`). Zwei Schreiber auf
   demselben Grid würden um Stempel konkurrieren — der PK schützt vor Dubletten, aber
   nicht vor Reibung. Keine Replicas.

### 8.4 Verifikation (scharf)

- [ ] `8.2`-Trockenlauf grün (aktuelle Stempel, keine Doppel, Live-Update sichtbar)
- [ ] Worker-Service läuft, Logs zeigen `🔴 Live-Daten-Stream startet` + `⏱️ Live-Anker = …`
- [ ] `max(time)` der `readings` wandert mit der Wall-Clock mit (Lücke < 1 Tick)
- [ ] `/overview` → `stream.active = true`, `last_reading_at` ≈ jetzt
- [ ] Nach manuellem Restart des Service: kein Doppel (`dup = 0`), lückenlose Fortsetzung
- [ ] DB-**Historie** wie gewollt (unangetastet bei Weg A; frisch auf „jetzt" bei Weg B)
