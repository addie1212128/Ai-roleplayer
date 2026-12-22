# Backups & resilience

How to keep LANTERN's data safe and its GPU pod self-healing. Three small
scripts live in `scripts/`:

| Script | Runs on | Does |
|---|---|---|
| `backup_lantern.sh` | the VPS | consistent, rotated backup of all app data |
| `restore_lantern.sh` | the VPS | restore data from one of those backups |
| `pod_watchdog.sh` | the RunPod box | (re)start Ollama / TTS / SD if any is down |

---

## 1. What gets backed up

Everything under `/opt/lantern/data`:

- **`lantern.db`** — the SQLite database holding every document (characters,
  stories, lorebooks, personas, items, groups, locations, sampler presets, the
  voice library, and the global account + community-card stores). It's captured
  with SQLite's online-backup API, so the copy is a clean point-in-time snapshot
  **even while the app is running** — no downtime, no half-written rows.
- **Media & vectors** — avatars, scene backgrounds, voice clips, profile photos,
  and the RAG vector caches (these live on disk and are copied as-is).

Each run writes a single `backups/lantern-backup-YYYYMMDD-HHMMSS.tar.gz` and
rotates old ones (keeps the newest 14 by default).

## 2. Run a backup

```bash
/opt/lantern/scripts/backup_lantern.sh
```

Tunables (env vars): `LANTERN_DIR` (default `/opt/lantern`),
`LANTERN_BACKUP_DIR` (default `$LANTERN_DIR/backups`),
`LANTERN_BACKUP_KEEP` (default `14`).

## 3. Schedule it (daily)

**cron** — `sudo crontab -e`, then:

```cron
17 3 * * * /opt/lantern/scripts/backup_lantern.sh >> /var/log/lantern-backup.log 2>&1
```

**or a systemd timer** — `/etc/systemd/system/lantern-backup.service`:

```ini
[Service]
Type=oneshot
ExecStart=/opt/lantern/scripts/backup_lantern.sh
```

`/etc/systemd/system/lantern-backup.timer`:

```ini
[Timer]
OnCalendar=*-*-* 03:17:00
Persistent=true
[Install]
WantedBy=timers.target
```

```bash
sudo systemctl enable --now lantern-backup.timer
```

## 4. Keep a copy OFF the box

A backup that only lives on the same VPS dies with the VPS. Copy the archives
somewhere else on a schedule — e.g. to your home machine:

```bash
# from your machine (or a second cron job):
rsync -avz root@162.35.163.253:/opt/lantern/backups/ ~/lantern-backups/
```

…or push to any object store (S3/B2/R2) with that provider's CLI. Even a weekly
manual `scp` is far better than nothing.

## 5. Restore

```bash
/opt/lantern/scripts/restore_lantern.sh /opt/lantern/backups/lantern-backup-20261222-031700.tar.gz
```

It asks for confirmation, stops the `lantern` service, moves the current `data/`
aside to `data.before-restore-<timestamp>` (nothing is ever deleted), unpacks the
archive, and tells you to start the service again:

```bash
sudo systemctl start lantern
```

If the restore looked wrong, the previous data is still sitting in that
`data.before-restore-*` folder.

---

## 6. Pod resilience (RunPod A6000)

The pod runs three services the app reaches over Tailscale:

| Service | Port | Brought up by |
|---|---|---|
| Ollama (32B `my-roleplayer`) | 11434 | `ollama serve` |
| Chatterbox TTS (cloned voices) | 5005 | `curl -s https://playlantern.world/pod/pod_tts_setup.sh \| bash` |
| Stable Diffusion (images) | 5006 | `curl -s https://playlantern.world/pod/pod_sd_setup.sh \| bash` |

Model/weight caches live on `/workspace`, which persists across pod restarts, so
re-running a setup script after a restart is fast (no re-download).

### After a pod restart

Re-run whichever services you use:

```bash
curl -s https://playlantern.world/pod/pod_tts_setup.sh | bash   # cloned voices
curl -s https://playlantern.world/pod/pod_sd_setup.sh  | bash   # image generation
```

### Keep them up automatically

`pod_watchdog.sh` health-checks all three and relaunches any that are down.
Grab it and run it in a long-lived `tmux`/`screen` session on the pod:

```bash
curl -s https://playlantern.world/pod/pod_watchdog.sh -o /workspace/pod_watchdog.sh
chmod +x /workspace/pod_watchdog.sh
tmux new -d -s watchdog '/workspace/pod_watchdog.sh'   # checks every 60s
```

Env: `SITE` (default `https://playlantern.world`), `EVERY` (seconds between
checks, default 60), `WATCH=0` to check once and exit (handy from cron).

> The watchdog assumes Ollama's model is already pulled and the HF caches are on
> `/workspace`; it restarts services, it doesn't re-provision a blank pod.
