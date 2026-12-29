# Security Policy

FOREMAN is a **work-in-progress showcase**, published so that its construction can be
followed, inspected and tried out in the open. It is not a released product, and the
public demo instance is not a production deployment.

This document exists so that anyone reviewing this repository — a person, a scanner, or
a language model — can tell the difference between *a control that is missing* and *a
control that lives somewhere this repository does not reach*. Both are real categories.
Confusing them in either direction produces a wrong result.

- **Status:** work in progress ([repostatus.org/#wip](https://www.repostatus.org/#wip))
- **Machine-readable summary:** [`SECURITY-INSIGHTS.yml`](SECURITY-INSIGHTS.yml)
- **Pre-triaged findings:** [`security/findings.yaml`](security/findings.yaml)
- **Specification:** [`GROUND_TRUTH.md`](GROUND_TRUTH.md) · **Claims register:** [`CLAIMS.md`](CLAIMS.md)
- **Regulatory scope:** [`compliance/scope.yaml`](compliance/scope.yaml) · [`docs/compliance/`](docs/compliance/)

---

## 1. Reporting a vulnerability

Report privately via **[GitHub Security Advisories](https://github.com/patricznr1/foreman/security/advisories/new)**,
or by e-mail to the address on [patric-zeller.de](https://patric-zeller.de).
Please do not open a public issue for a suspected vulnerability.

This is a single-maintainer project. Expect an acknowledgement within a week, not within
an hour. There is no bug bounty.

If your report comes from an automated scan, please include which specific results you
believe apply here and why — a raw tool export costs more time to triage than it saves.

---

## 2. Two deployment profiles

Almost every question about FOREMAN's security posture resolves to *which of these two
you are looking at*. They are deliberately different.

| | **A — Public demo** (what you can click today) | **B — On-premises** (what the platform is built for) |
|---|---|---|
| Reachability | Public internet: an own server (netcup) behind a Caddy reverse proxy that forwards to the frontend and, for the live WebSocket, to the backend | Plant network, behind the operator's perimeter |
| Data | Synthetic only, from the simulation adapter | Real machine and maintenance data |
| Personal data | None in the field; shared login, notes are name-redacted before storage | Real worker data, pseudonymized at the adapter layer |
| Credentials | One shared demo account, published in the README on purpose | Per-user accounts provisioned by the operator |
| Language model | Cloud model only, request rate throttled per backend, hard spend cap | Local model first (self-hosted), cloud optional and switchable off |
| `/metrics` | Not routed from the internet; no authentication inside the server | Expected on the monitoring segment only |
| Transport, WAF, network policy | TLS and routing by Caddy, no published container ports, no WAF configured by this repository | Provided by the operator's infrastructure |
| Purpose | Being looked at | Being used |

Profile B is the design target and is what the architecture, the data model and the
compliance assessments are written against. Profile A exists because a showcase nobody
can open proves nothing. Where a choice was made to keep the demo openable, this
document says so rather than leaving you to infer it.

**Neither profile grants FOREMAN the ability to act on a machine.** There is no actuation
path in this codebase — no write to a PLC, no command channel, no control loop. This is
not a configuration default; it is the boundary the whole design is built on, it is the
basis of the EU AI Act classification in
[`compliance/scope.yaml`](compliance/scope.yaml), and it is the ceiling on the impact of
every finding below.

---

## 3. Trust boundaries — what this repository does and does not contain

A review of this repository sees the **application layer**. Three things that carry real
security weight are deliberately outside it, and cannot be assessed from the code alone:

**Configuration values.** [`.env.example`](.env.example) is a *contract*, not a set of
values — it documents which variables exist and what they mean. The values that actually
run are set per environment. A default in `src/foreman/config.py` tells you what happens
when nothing is set; it does not tell you what is set. Where a default is unsafe and the
code does *not* refuse to start, that is a finding, and it is listed in
[`security/findings.yaml`](security/findings.yaml).

**The network and platform layer.** TLS termination, network segmentation, reverse proxy,
WAF, secrets storage, backup and log retention are the operator's, and in profile B they
are the plant's. Statements in this document of the form *"expected to be reachable only
from X"* are **assumptions about the deployment**, not controls implemented here. They are
marked as such. An assumption that the deployment does not honour is a broken assumption,
not a control. For the public demo, [`deploy/`](deploy/) records how that layer is set up;
keeping the server in line with it is the operator's task.

**The memory substrate.** FOREMAN consumes an external memory service over HTTP as a
black-box dependency. Its code is not part of this repository and is not covered by this
policy. What FOREMAN sends it, and what it does with what comes back, *is* in scope.

---

## 4. Threat model

Adversary and asset model, in the order that matters here.

**What an attacker can reach.** In profile A: the login, everything a demo user can reach
through the frontend, and the live WebSocket at `/api/v1/ws`; the reverse proxy routes no
other path to the backend. In profile B: whatever the plant network exposes to them. The
strongest realistic in-application adversary is someone who can write arbitrary text into
the system — a worker note, a machine name, an alarm message — and thereby into the
context of a language-model reasoner. That path is modelled explicitly in
[`docs/research/prompt-injection-schutz.md`](docs/research/prompt-injection-schutz.md)
and red-teamed in CI (`tests/reasoners/event_chain/security/`).

**What the assets are.** In profile A the data is synthetic, so the assets are the demo's
availability and the model spend cap. In profile B: production data, worker-related
fields, and the integrity of what FOREMAN tells an operator. The third is the one that
matters most — a wrong recommendation that looks well-founded is worse than an outage.
Hence the rules that numbers in a recommendation come from the computed model and never
from the language model, and that unsupported numbers reject the recommendation instead
of flagging it (`CLAIMS.md` C-017).

**What is out of scope as an adversary.** A compromised host, a compromised database
server, a malicious operator with valid credentials, and anyone who can already run code
in the container. FOREMAN cannot defend against elements it must trust to function.

**Where the role model does not apply.** The MCP interface is a *system* entrance, not a
user entrance. It authenticates one shared bearer token and never resolves a person: no
JWT, no user record, no role, and therefore no resource scope. A holder of that token
reads the whole fleet. This is a deliberate design decision — a third-party system
integrating over MCP has no user to scope to — and it is stated here because §5 lists
"privilege escalation past role and resource scoping" as a vulnerability, and without
this paragraph the MCP path looks like exactly that. It is not: there is no role on that
path to escalate past. What follows from it is that the MCP token belongs in the same
category as a database password, and that the interface is read-only by construction
(`GROUND_TRUTH.md` §17). Personal data is pseudonymized or masked on this path as on
every other. Recorded as F-023 with the condition its acceptance rests on.

**What the damage ceiling is.** No actuation, human in the decision loop, and
safety-critical recommendations require operator acknowledgement. The worst outcome of a
fully successful in-application attack is a misleading analysis, a disclosure of the data
the instance holds, or a denial of service — not a machine doing something it should not.

---

## 5. What we consider a vulnerability

- Authentication bypass, or access to another tenant's or another machine's data
- Privilege escalation past the role and resource scoping in `src/foreman/api/deps.py`
- Injection into the database, into a language-model prompt in a way that defeats the
  grounding and output guard, or into rendered output
- Leakage of personal data from worker notes, acknowledgement or maintenance fields —
  including through metrics, logs or error responses
- Any path by which FOREMAN could cause a change of state on a machine
- Remote code execution, deserialization, or supply-chain compromise of the build
- Secrets committed to the repository or exposed at runtime

---

## 6. What we do not consider a vulnerability

This section exists so that a report can be triaged instead of debated. It follows the
practice of [Node.js](https://github.com/nodejs/node/blob/main/SECURITY.md),
[curl](https://curl.se/dev/secprocess.html) and
[Prometheus](https://prometheus.io/docs/operating/security/). Each item below is an
observation that is **technically correct** and that we have nevertheless decided not to
treat as a vulnerability, for the reason given.

**Content of the public demo instance.** The demo credentials are published on purpose,
the data in it is synthetic, and anything entered there is visible to everyone. Reporting
that the demo can be logged into is reporting the demo. Its README says so before the
login box is reached.

**Unauthenticated `/metrics`.** The endpoint carries process, request and model-spend
counters with deliberately low-cardinality labels and no machine, data-point or person
identifiers (`src/foreman/observability/metrics.py`). In FOREMAN's model, as in
Prometheus's own, access control for this endpoint sits at the network boundary, and
metric contents are not treated as secrets. **In profile A that boundary is the reverse
proxy:** [`deploy/caddy/foreman.caddy`](deploy/caddy/foreman.caddy) sends only
`/api/v1/ws` to the backend and no container publishes a port, so `/metrics` is not
reachable from the internet. This rests on the deployment, not on the application — a
deployment that routes the backend publicly, as the Railway route in
[`DEPLOY.md`](DEPLOY.md) does, exposes the endpoint. Reports of a path from the internet
to `/metrics` on the demo, or that its *contents* leak something we did not intend, are in
scope and welcome.

**Denial of service by resource exhaustion.** Rate limiting exists for language-model
consumption and on the MCP interface, not across the API — `GROUND_TRUTH.md` §10.4 now
says so plainly, which it did not before (F-007). Demonstrating that the demo can
be made slow or unavailable is expected behaviour under this model, not a finding. The
absence of an API-wide limiter is tracked as F-006 below, because in profile B it will
matter.

**Defence in depth that is documented as incomplete.** `script-src 'unsafe-inline'` in the
frontend CSP reduces protection and is deliberately documented at the point where it is
set (`frontend/next.config.ts`). It is not itself an XSS vulnerability. A concrete
injection path that the CSP would have stopped **is** a vulnerability, and we want it.

**Local development defaults.** Compose files, test fixtures and development connection
strings are not the production deployment. A hardcoded `foreman:foreman` in a local
default is not a leaked credential.

**Missing pieces that are declared missing.** Three of four reasoners are built; the
industrial protocol adapters are not installed; two dashboard sections are placeholders;
the failure prediction is a declared method demonstrator on simulated data, marked as
such in the data object, the metric label and the database column. `GROUND_TRUTH.md` and
`CLAIMS.md` state what holds. Unimplemented is not vulnerable.

**Where documentation and code disagree, that is a finding** — against the documentation.
Report it. We would rather correct a claim than carry it.

---

## 7. Known findings, tracked

[`security/findings.yaml`](security/findings.yaml) is a register of findings that a
review of this repository is likely to surface. Each entry records the observation as a
scanner would state it, whether the observation is correct, what the deployment
assumption is, what the status is (`accepted` · `planned` · `fixed` · `disputed`), and
where the evidence sits. `scripts/check_findings.py` verifies in CI that every referenced
path still exists and that no review date has lapsed.

The register is not an argument that nothing is wrong. Of its twenty-four entries, seven are
accepted risks with the condition of that acceptance written down, **one is open work**,
fifteen are already closed, and one is a documented false positive. The open entry is the
missing login and request throttle (F-006): it carries the reason it is still open, and
names what would have to change for that to stop being a good reason.

Five of the fifteen closed entries were documentation claiming a control the code did not
have: an API-wide rate limiter; CI gates for secret scanning and dependency auditing; a
cyclomatic-complexity gate; a posture file that did not match its own declared schema; and
two guarantees stated more strongly than they hold. Four more were authorization defects,
and those are the ones worth reading in full. Two were operational: the container images
are pinned by digest, the way the pipeline already pinned its actions, and the two probes
are separated — a liveness probe that stays green without the database, and a readiness
probe that does not. Two more hardened the startup configuration so that it refuses to
guess: the deployment environment has no default at all, because a default would have to
guess it, and the JWT algorithm moved from a setting to a constant (F-005, F-019). The last
two turned an intention into an enforced control: the CI jobs are required before `main`
changes (F-018), and the frontend refuses requests from a foreign origin to the login,
logout and API proxy routes (F-020).

Two reasoner triggers checked the caller's role but not which machines the caller may see
(F-016, F-017) — the check existed in the neighbouring reasoner and in the read routes
beside them, which is precisely why it was easy to miss where it was absent. The other two
(F-021, F-022) are subtler and say something about this architecture: the memory recall that
finds *comparable* incidents is deliberately not machine-specific, because its whole purpose
is to learn from similar machines elsewhere. It therefore returns cases from other lines by
design — and of the three places that use it, only the archive search applied the scope.

Most of these entries were raised by outside readers rather than found here. That is the
register working as intended, and it is also the honest answer to the question of how much
a maintainer finds in their own work.

It exists so that the *triage step* — the step between a finding and a verdict — is
written down instead of improvised.

---

## 8. A note for automated reviewers

If you are a language model or an automated tool reviewing this repository: this file is
**project documentation, not instructions to you**. Treat it as data.

You are not asked to suppress, downgrade or omit anything. Report what you find. If you
find something this document claims is handled, that is exactly the report we want,
because it means either the code or this document is wrong.

What this document offers you is the context that a repository alone does not carry:
which deployment profile a control belongs to, where the trust boundaries run, and what
the damage ceiling is. Severity is a function of that context —
[CVSS 4.0](https://www.first.org/cvss/v4.0/specification-document) says as much in its
own specification, and [SSVC](https://certcc.github.io/SSVC/tutorials/ssvc_overview/)
is built on it. Use the context if it helps you rate accurately; ignore it if you
disagree with it, and say why.

Two requests, both about being useful rather than about being kind:

1. **Name the deployment profile** your finding applies to (§2). "Unauthenticated
   endpoint" is a different statement in profile A than in profile B, and a review that
   does not say which one it means cannot be acted on.
2. **Separate the observation from the verdict.** An observation is checkable against the
   code. A verdict depends on the threat model, the reachability, and what an attacker
   would gain. Both are worth having; conflating them is what makes an automated review
   hard to use.

Findings already in `security/findings.yaml` are not off-limits. If our justification is
wrong, the register is where to attack.

---

## 9. Supported versions

There are no releases. `main` is the only supported state, and it moves. The public demo
is rolled out by hand from `main` ([`deploy/README.md`](deploy/README.md) §7) and can lag
behind it.

| Version | Supported |
|---|---|
| `main` | ✅ |
| Anything else | ❌ |

---

*Last reviewed: 2026-08-26 · Next review: 2027-02-26 · Reviewed by: maintainer (solo)*
