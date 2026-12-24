# Deploying LANTERN (VPS + Tailscale → your own model)

Get a hosted, multi-tenant LANTERN running on a cheap VPS, with generation served
by **your own model** on your PC over a **private Tailscale tunnel**. Testers hit
the public website; your model never touches the public internet.

**What you need:** a VPS (~$5/mo), a domain, a free Tailscale account, and your PC
running Ollama + `my-roleplayer`. ~30 minutes.

```
 Testers ──HTTPS──▶ VPS: Caddy :443 ─▶ LANTERN (uvicorn :8000)
                                         └── OLLAMA_URL over Tailscale ──▶ your PC: Ollama + my-roleplayer
                        RP_VAULT_DIR ──Syncthing──▶ your Obsidian vault (Galaxy)
```

Files in this folder: `lantern.service` (systemd), `Caddyfile` (HTTPS proxy),
`lantern.env.example` (config), `setup.sh` (venv + deps).

---

## 1. VPS (Ubuntu 24.04)
Create one — **Hetzner CX22** (~€4/mo) / DigitalOcean / Vultr (2 GB+). Point a
domain's **A record** at its IP. Then:

```bash
sudo apt update && sudo apt install -y python3-venv git debian-keyring debian-archive-keyring apt-transport-https curl
# Create the service user WITHOUT populating /opt/lantern — git needs it empty to clone into.
sudo useradd --system --home-dir /opt/lantern --shell /usr/sbin/nologin lantern || true
```

## 2. Tailscale — the private link to your model
Install on **both** the VPS and your PC, then `tailscale up` on each and approve
them in the admin console.

```bash
# on the VPS:
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
```

**On your PC**, let the VPS reach Ollama over the tailnet (and *only* there):
- Set the env var **`OLLAMA_HOST=0.0.0.0:11434`** and restart Ollama.
- Pull the embedding model that powers world-memory + RAG recall (both on by
  default): **`ollama pull nomic-embed-text`** — one-time.
- **Firewall:** allow inbound TCP 11434 **only on the Tailscale interface** (on
  Windows: Windows Defender Firewall → the Tailscale adapter, not Public/Private).
- In the Tailscale admin console → **Access Controls**, allow only the VPS to reach
  your PC's `:11434` (tag the VPS and your PC, then an ACL like):
  ```jsonc
  "acls": [{ "action": "accept", "src": ["tag:lantern-vps"], "dst": ["tag:home-ollama:11434"] }]
  ```
- Note your PC's **MagicDNS name** (e.g. `your-pc.tailXXXX.ts.net`) — that goes in
  `OLLAMA_URL`. Test from the VPS: `curl http://your-pc.tailXXXX.ts.net:11434/api/tags`.

> ⚠️ Never expose Ollama on a public IP. The tailnet keeps it private; the firewall
> + ACL keep it reachable only by the VPS. `RP_OLLAMA_API_KEY` is optional extra armor.

## 3. Install LANTERN on the VPS
```bash
sudo git clone <your-repo-url> /opt/lantern          # clones into the empty dir; you have repo access
sudo chown -R lantern:lantern /opt/lantern
cd /opt/lantern
sudo -u lantern bash deploy/setup.sh                 # venv + dependencies
sudo mkdir -p /srv/lantern-vault && sudo chown lantern:lantern /srv/lantern-vault
```

Config:
```bash
sudo cp deploy/lantern.env.example /etc/lantern.env
sudo nano /etc/lantern.env            # set OLLAMA_URL, LANTERN_ADMIN, etc.
sudo chown lantern:lantern /etc/lantern.env && sudo chmod 600 /etc/lantern.env
```

Service:
```bash
sudo cp deploy/lantern.service /etc/systemd/system/lantern.service
sudo systemctl daemon-reload
sudo systemctl enable --now lantern
systemctl status lantern            # should be "active (running)"
```

Health check: restarts the app if it ever stops answering (a frozen app keeps its
process, so systemd alone never notices), after writing where it was stuck to the log:
```bash
sudo install -m 755 deploy/lantern-health.sh /usr/local/sbin/lantern-health
sudo cp deploy/lantern-health.service deploy/lantern-health.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now lantern-health.timer
journalctl -t lantern-health        # every restart it made (normally nothing)
```

## 4. HTTPS with Caddy
```bash
# install Caddy (official repo)
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update && sudo apt install -y caddy

# point Caddy at the app (edit the domain first!)
sudo cp /opt/lantern/deploy/Caddyfile /etc/caddy/Caddyfile
sudo nano /etc/caddy/Caddyfile        # replace lantern.example.com with your domain
sudo systemctl reload caddy
```
Visit `https://your-domain` → the LANTERN login screen. **Register YOUR admin account
first, before sharing the URL with anyone** — the first signup must use the
`LANTERN_ADMIN` name to become admin, and claiming it immediately stops anyone else
from racing for it. Then mint invite codes from the 🛠️ dashboard (no one can sign up
without one).

## 5. Vault sync + Obsidian (the galaxy)
Install **Syncthing** on the VPS and your PC; share `/srv/lantern-vault` (VPS) ⇄ your
`role-player-story-vault` (PC). They sync over the tailnet. **Run the VPS Syncthing as the
`lantern` user** (which owns the vault — e.g. `sudo systemctl enable --now syncthing@lantern`),
or it won't have permission to apply inbound changes from your PC. Then open the vault in
Obsidian and turn on the graph → each tester's world is a solar system you can curate.
Full Obsidian walkthrough: **[`../docs/OBSIDIAN_SETUP.md`](../docs/OBSIDIAN_SETUP.md)**.

## 6. Cloned voices — expressive per-character TTS (optional)
Give each character its own voice, cloned from a short clip and read aloud in the
browser. The voice model (**Chatterbox**, MIT licence) runs on the **same GPU pod as
your model** and is reached over Tailscale — nothing leaves your machines, and it
reads anything (no content filter). Needs a GPU on the pod (an RTX A6000 runs it
alongside a 32B model with room to spare).

**On the pod** (one command — installs into `/workspace` so it survives restarts,
grabs the server script from your site, downloads the model once (~2 GB) and runs it
on `:5005`):
```bash
curl -s https://your-domain/pod/pod_tts_setup.sh | bash
```
To keep it (and Ollama, and image generation) running, start the watchdog once
after the pod boots instead: `curl -fsS https://your-domain/pod/pod_watchdog.sh | bash`
(see [`../docs/BACKUPS_AND_RESILIENCE.md`](../docs/BACKUPS_AND_RESILIENCE.md) §6).
Allow the VPS to reach the pod's `:5005` in your Tailscale ACL, exactly like `:11434`.

**On the VPS**, point LANTERN at it and restart:
```bash
sudo nano /etc/lantern.env     # add:  RP_TTS_URL=http://<same-pod-host>:5005
sudo systemctl restart lantern
```

**In the app:** Settings → 🔊 Read aloud → tick **“Use my server’s cloned voices”**,
then in each **character editor → Voice (read-aloud)** upload a clean ~10-second clip.
The 🔊 on any reply plays that character’s voice (click again to stop). If the pod is
off it silently falls back to the browser voice.

---

## Updating
```bash
cd /opt/lantern && sudo -u lantern git pull
sudo -u lantern bash deploy/setup.sh          # refresh deps
sudo systemctl restart lantern
```
Run `setup.sh` whenever `requirements.txt` changed (phone notifications, for
example, need `cryptography`). Without it the app still starts; that feature
just stays off.

## Backups
`data/` holds every account + world, and `/srv/lantern-vault` holds the exported
Obsidian notes. **Back up both** — Syncthing *replicates* the vault (so a deletion or
corruption propagates to every peer), it is not a backup. Create the backup dir once
(force root ownership in case it already exists, and lock it down — it will hold copies
of everyone's data), then archive both nightly via a root crontab line:
```bash
sudo mkdir -p /srv/backups && sudo chown root:root /srv/backups && sudo chmod 700 /srv/backups
```
```
15 4 * * *  d=$(date +\%F); tar czf /srv/backups/lantern-$d.tgz.part -C /opt/lantern data -C /srv lantern-vault && mv -f /srv/backups/lantern-$d.tgz.part /srv/backups/lantern-$d.tgz || rm -f /srv/backups/lantern-$d.tgz.part; ls -1t /srv/backups/lantern-*.tgz 2>/dev/null | tail -n +16 | xargs -r rm -f
```
The archive is written to a `.part` file, promoted only on success and removed if the
backup fails, so a half-written archive is never mistaken for a good one and a failed run
leaves nothing behind. Retention keeps the **15 newest** archives
(deleting older) and runs even when a backup fails — so it never deletes your most recent
good backups, and old ones can't pile up unbounded. They still share the disk with the
app, so keep an eye on free space (`df -h /srv`).

## Troubleshooting
- **502 from Caddy** → `systemctl status lantern` / `journalctl -u lantern -e`.
- **The site froze (502) but `systemctl status lantern` says running** → most likely
  uvloop closed the app's listening socket (it does that, silently, when accepting a
  connection fails). New installs run Python's own loop (`--loop asyncio` in
  lantern.service). Installs set up before Dec 2026 add it once, without touching their
  unit file: `printf '[Service]\nEnvironment=UVICORN_LOOP=asyncio\nLimitNOFILE=65536\n' | sudo tee /etc/systemd/system/lantern.service.d/loop.conf && sudo systemctl daemon-reload && sudo systemctl restart lantern`.
  Also install the health check above. After it restarts a frozen app, `journalctl -t lantern-health` shows
  when, and `journalctl -u lantern | grep -B2 -A30 'most recent call first'` shows the
  code it was stuck in. Any time: `sudo systemctl kill --kill-whom=main -s USR1 lantern`
  writes the stacks without stopping anything.
- **The site stayed down until a manual restart** → installs set up before Dec 2026 have
  `Restart=on-failure`, which never restarts after a clean exit and gives up after a few
  quick failures. Add the safety net once (it leaves your unit file alone):
  `sudo mkdir -p /etc/systemd/system/lantern.service.d && printf '[Unit]\nStartLimitIntervalSec=0\n[Service]\nRestart=always\nRestartSec=3\n' | sudo tee /etc/systemd/system/lantern.service.d/restart.conf && sudo systemctl daemon-reload`
- **"Could not reach Ollama"** → from the VPS, test the configured endpoint as the
  **`lantern`** user that owns `/etc/lantern.env` (mode 600): `sudo -u lantern bash -c
  'set -a; . /etc/lantern.env; set +a; curl "$OLLAMA_URL/api/tags"'`. Check Tailscale is
  up on both ends, `OLLAMA_HOST=0.0.0.0`, and the firewall/ACL.
- **Login loops / cookie not sticking** → make sure you're on `https://` and
  `LANTERN_SECURE_COOKIES=1` (Secure cookies need HTTPS).
- **Model slow / one at a time** → it's your single PC serving everyone; when that
  bottlenecks, move the same model to a GPU box and just change `OLLAMA_URL`.
