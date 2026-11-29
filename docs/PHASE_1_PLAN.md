# LANTERN — Phase 1 Plan (hosted, multi-tenant)

_Turn LANTERN into a real website where invited testers each build an **isolated
world** on **your own model**, with **you** as admin. Follows Phase 0 (shipped).
See [`HOSTED_PLATFORM_PLAN.md`](HOSTED_PLATFORM_PLAN.md) for the overall vision._

## ✅ Decisions locked

| Decision | Choice | Why |
|---|---|---|
| **Model** | **Your own** `my-roleplayer` (Ollama) | Already the default backend; shipped. |
| **Where the model runs** | **Your PC** to start → a GPU box you control later | Cheapest; it's literally your tuned model. |
| **Server ↔ model link** | **Tailscale** (private mesh) | The link is point-to-point (VPS ↔ your PC); your model never touches the public internet. |
| **Web host** | **A cheap VPS** (Hetzner CX22 ≈ €4/mo, or DigitalOcean/Vultr $6) | Full control; can run the Tailscale client; the app is light (GPU work is on your PC). |
| **HTTPS** | **Caddy** reverse proxy (auto Let's Encrypt) | One-line TLS. |
| **Vault sync** | **Syncthing** (VPS `RP_VAULT_DIR` ↔ your Obsidian vault) | Real-time, free, runs over the same tailnet. |
| **Sign-in** | **Invite codes** → username + password | You control exactly who's in; no email server; revocable. |

**All-in cost:** ~**$5–7/mo** (VPS) + ~$10/yr (a domain) + your electricity. Tailscale,
Syncthing, Caddy, and your model are free.

---

## Architecture after Phase 1

```
   Testers                         VPS (~$5/mo, Hetzner)                      Your PC (home)
 ┌──────────┐   HTTPS    ┌──────────────────────────────────────┐        ┌───────────────────────┐
 │ browser  │ ─────────▶ │ Caddy :443  ─▶  LANTERN (uvicorn)     │        │  Ollama + my-roleplayer│
 │ (login)  │            │   ├─ accounts / sessions (invite codes)│        │  (GPU)                 │
 └──────────┘            │   ├─ per-request storage.set_scope(uid)│        └───────────▲───────────┘
                         │   │    → data/users/<uid>/… (isolated) │                    │ Tailscale
                         │   ├─ admin dashboard (you)             │  OLLAMA_URL over   │ (private,
                         │   └─ /vault  (RP_VAULT_DIR) ───────────┼── Syncthing ──┐    │  encrypted)
                         │                      tailnet:11434 ────┼───────────────┼────┘
                         └──────────────────────────────────────┘               │
                                                                                 ▼
                                                                       Your Obsidian vault
                                                                       (Galaxy view of all worlds)
```

- Testers hit the **public website**; they never touch the tunnel.
- The VPS reaches **your model** only over the **private tailnet**.
- Each tester's data is sealed under `data/users/<uid>/` (Phase 0c's scope seam).
- Their worlds land in **your** vault; Syncthing mirrors it to your Obsidian.

---

## Part A — Infrastructure (▶ you run these; I'll provide exact files)

### A1. VPS
1. Create a VPS — **Hetzner Cloud → CX22** (2 vCPU, 4 GB, ~€4/mo); Ubuntu 24.04.
   (DigitalOcean/Vultr $6 droplets work too — 2 GB+ recommended.)
2. A domain pointed at the VPS IP (an `A` record). A cheap `.xyz`/`.com`, or a free
   DuckDNS subdomain. Needed for clean HTTPS.

### A2. Tailscale (the private link)
1. Make a free Tailscale account. Install on **both** the VPS and your PC; run
   `tailscale up` on each and approve them.
2. **Expose your model to the tailnet only.** On your PC set Ollama to listen past
   localhost, then lock it down:
   - Set env var `OLLAMA_HOST=0.0.0.0:11434` and restart Ollama.
   - **Windows Firewall:** allow inbound TCP 11434 **only on the Tailscale adapter**
     (not Public/Private) — so it's reachable over the tailnet, nothing else.
3. **Tailscale ACL** (admin console → Access Controls): allow only the VPS node to
   reach your PC's port 11434. Example:
   ```jsonc
   "acls": [
     { "action": "accept", "src": ["tag:lantern-vps"], "dst": ["tag:home-ollama:11434"] }
   ]
   ```
   (tag the VPS `lantern-vps` and your PC `home-ollama`.)
4. Note your PC's **MagicDNS name** (e.g. `home-pc.tailxxxx.ts.net`). On the VPS the
   app will use `OLLAMA_URL=http://home-pc.tailxxxx.ts.net:11434`.

> Defense-in-depth: also set `RP_OLLAMA_API_KEY` (already supported) and have your PC
> check it — optional on a private tailnet, cheap insurance if you later go public.

### A3. Deploy LANTERN on the VPS (I'll ship these files)
- A `deploy/` folder in the repo: a **systemd** unit (`lantern.service`), a
  **Caddyfile** (`your-domain → 127.0.0.1:8000`, auto-HTTPS), and a short
  `deploy/README.md` with the copy-paste commands (clone, venv, env file, enable
  service, start Caddy).
- Env on the VPS (`/etc/lantern.env`): `OLLAMA_URL` (tailnet), `RP_VAULT_DIR=/srv/lantern-vault`,
  `HOST=127.0.0.1`, `PORT=8000`, `LANTERN_SECRET=<random>`, `LANTERN_ADMIN=<you>`.

### A4. Vault sync
- Install Syncthing on the VPS and your PC; share `/srv/lantern-vault` (VPS) ⇄ your
  Obsidian vault folder (`role-player-story-vault`). Syncthing peers over the tailnet.
- Open your vault in Obsidian with the **Galaxy** plugin → every tester's world is a
  solar system you can browse and pull from.

---

## Part B — Code (⚙ I build these, each tested, each a milestone)

### M1 — Accounts + isolation (the core) ✅ DONE
_Shipped: `app/auth.py` (invite codes, pbkdf2 passwords, server-side sessions), a
global accounts store, the auth middleware that per-request `set_scope(uid)` + gates
`/api/*`, signup/login/logout/me + admin invite endpoints, and a login/signup overlay.
Dormant unless `LANTERN_ACCOUNTS=1`. 20 API checks (isolation, invites, login/suspend)
+ a real-browser signup flow, all green._

- **`app/auth.py`** (new): invite codes; user records (username, bcrypt/pbkdf2 password
  hash, role, flags: age-confirmed, content-allowed, suspended); signed-cookie sessions.
- **`app/storage.py`**: a small **global** accounts store (`data/_accounts/…`) that is
  *not* scoped (users/invites live outside any user's sandbox).
- **`app/main.py`**: replace the single shared-token middleware with an **auth
  middleware** that, per request, resolves the session → `storage.set_scope(user_id)`
  (reset after) and gates `/api/*` (401 otherwise; signup/login/static open). This
  wires Phase 0c, so *every* existing endpoint becomes per-user isolated with no
  per-endpoint changes.
- Endpoints: `POST /api/signup` (invite code + age gate), `/api/login`, `/api/logout`,
  `GET /api/me`.
- **Frontend**: a small login/signup screen in front of the app; otherwise unchanged.
- **Tests**: isolation across users (one can't read another's stories/characters),
  invite-code single-use, login/logout, scope reset between requests.

### M2 — Admin dashboard (you) ✅ DONE
_Shipped: admin endpoints (`GET /api/admin/users` with per-user counts,
`POST /api/admin/users/{id}/suspend` with a self-suspend guard, read-only
`GET /api/admin/users/{id}/world` via `using_scope`, `POST /api/invites/{code}/revoke`)
+ a 🛠️ admin modal (users with suspend/peek, invites with copy/revoke/new). 14 API
checks + a real-browser admin-panel run, all green._

- `GET /api/admin/users` (list), `POST /api/admin/users/{id}/suspend` (disable + kill
  sessions), `POST /api/admin/invites` / `GET /api/admin/invites` (issue/list/revoke),
  `GET /api/admin/users/{id}/world` (read-only peek via `using_scope`).
- Admin-only UI panel (visible when `me.role == "admin"`).
- **Tests**: admin gating (non-admin → 403), suspend blocks login, read-only peek.

### M3 — Per-user media ✅ DONE
_Shipped: avatars/backgrounds/hero write to the user's scoped dir and are served by
authed, scope-aware `/avatars` & `/backgrounds` routes (replacing the static mounts),
so one tester can't fetch another's images; backup is scoped too. Single-user mode
unchanged. Isolation tests + browser media checks green._

- Scope avatars/backgrounds/hero per user (the "media stays global" TODO from Phase 0c):
  store under the user's scope and serve them through an **authed** route that respects
  scope, instead of the shared static mount.
- **Tests**: a user's avatar/background isn't reachable by another user.

### M4 — Safety ✅ DONE
_Shipped: a per-account **content boundary** (`content_allowed`, off by default) that
strips the character's intimate section from the prompt, admin-toggled
(`POST /api/admin/users/{id}/content` + a 🔞 button); a per-account **rate limit**
(`RP_RATE_LIMIT` messages/min) on chat; the age gate was already in M1. Tests green._

- **Age gate** on signup (18+ confirm, stored). **Per-account content boundary**
  (intimate on/off, admin-set, enforced in prompt assembly). **Rate limit** per account
  (simple per-user request/token budget). Admin **suspend** already from M2.
- **Tests**: content-off strips intimate sections; rate limit returns 429; age gate required.

### M5 — Per-user world export ✅ DONE
_Shipped: in accounts mode the export namespaces the vault output as
`Worlds/<username> - <world>/`, so testers never collide in the one shared vault and
each stays its own solar system; an admin can export any tester's world via `uid`.
Single-user export unchanged. Tests green._

- Scoped `export-world` already writes under the user's data; namespace the vault output
  as `Worlds/<username>/<world>/` so your vault stays organized per tester. Admin can
  export any user's world (via `using_scope`).
- **Tests**: two users' exports land in separate vault folders; galaxy index lists both.

Each milestone ships green on the same PR flow as Phase 0 (both suites + CI).

---

## Security checklist (baked into M1–M4)
- [ ] Passwords hashed (bcrypt/pbkdf2), never stored plaintext.
- [ ] Sessions = signed, httpOnly, Secure cookies; `LANTERN_SECRET` from env.
- [ ] HTTPS only (Caddy); HTTP → HTTPS redirect.
- [ ] Ollama reachable **only** over the tailnet (firewall + ACL); never public.
- [ ] `/api/*` requires a session; `/api/admin/*` requires admin.
- [ ] Invite codes single-use + revocable; no open signup.
- [ ] Per-account rate limit; admin can suspend instantly.
- [ ] Age gate + per-account content boundary.
- [ ] A short terms notice testers accept ("your world may be used in my game").
- [ ] Nightly backup of `data/` + vault (a cron `tar` to a second disk / object store).

---

## Open sub-decisions (recommended defaults — I'll use these unless you say otherwise)
1. **Admin account** → the username in `LANTERN_ADMIN`; first signup with the matching
   name becomes admin. (Simple, no special flow.)
2. **Sessions** → signed cookie (not a bearer token), so the browser just works.
3. **Age gate** → 18+ confirmation required at signup (the bot supports intimate content).
4. **Intimate content for testers** → **off by default**, you flip it on per account.
5. **Domain** → you grab one; I'll template the Caddyfile with a placeholder.

---

## What I need from you to start **M1**
Nothing blocking — I can build **M1 (accounts + isolation)** now against the defaults
above; it runs locally and needs no VPS yet. The infra (A1–A4) is yours to run when
M1–M4 are built, and I'll have the `deploy/` files ready by then.

**Say "build M1" and I'll start.** Or adjust any default first.
