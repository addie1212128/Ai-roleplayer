# Backups & resilience

How to keep LANTERN's data safe and its GPU pod self-healing. Three small
scripts live in `scripts/`:

| Script | Runs on | Does |
|---|---|---|
| `backup_lantern.sh` | the VPS | consistent, rotated backup of all app data |
| `restore_lantern.sh` | the VPS | restore data from one of those backups |
| `pod_watchdog.sh` | the RunPod box | start Ollama / TTS / SD and restart any that stop |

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

| Service | Port | Started by |
|---|---|---|
| Ollama (32B `my-roleplayer`) | 11434 | `ollama serve` |
| Chatterbox TTS (cloned voices) | 5005 | `pod_tts_setup.sh` |
| Stable Diffusion (images) | 5006 | `pod_sd_setup.sh` |

### One command after the pod boots

```bash
curl -fsS https://playlantern.world/pod/pod_watchdog.sh | bash
```

That starts `pod_watchdog.sh` in the background (closing the terminal is fine).
On its first check it starts whatever is down, then checks every 60 seconds and
restarts anything that stops. Run the same line again any time: it swaps in the
latest watchdog and leaves the services running.

Day to day:

```bash
bash /root/lantern-pod/pod_watchdog.sh status        # up / still starting / down, with the latest log line
bash /root/lantern-pod/pod_watchdog.sh restart sd    # restart one service: sd | tts | ollama | all
bash /root/lantern-pod/pod_watchdog.sh stop          # stop watching (the services keep running)
```

Logs: `/root/lantern-pod/logs/` (`watchdog.log`, `ollama.log`, `tts.log`, `sd.log`).

How it behaves:

- **Nothing blocks.** Each service starts in the background, in its own session,
  so a slow one never holds up the others.
- **One copy each.** The setup scripts hold a lock while they install, load and
  run, so a second start (by hand or by the watchdog) exits straight away. A
  service that's still loading is left alone; the image model takes minutes.
- **Hangs and crashes.** A service that was up and stops answering for 3 checks
  in a row is restarted. One that crashes while starting is retried after 1, 2,
  4… minutes (at most 15), so a broken install doesn't loop every minute.
- **Ollama comes back the same way.** The watchdog saves the `OLLAMA_*` settings
  of the running server (in `/workspace/lantern-pod/ollama.env`, so they survive
  a pod restart) and reuses them. Settings in the watchdog's own environment
  win; if nothing is known it uses `OLLAMA_HOST=0.0.0.0:11434`.

Env: `SITE` (default `https://playlantern.world`), `EVERY` (seconds between
checks, default 60), `HANG_CHECKS` (default 3), `SERVICES` (default
`ollama tts sd`), `WATCH=0` for a single check pass (e.g. from cron).

> A pod restart resets everything outside `/workspace`, the watchdog included, so
> run the one-liner again (and bring Tailscale back up if yours doesn't). The
> watchdog restarts services; it doesn't re-provision a blank pod (Ollama's
> model must already be pulled).

### Why the image server starts faster now

`/workspace` is a network volume: it keeps files across pod restarts, but reading
a model straight off it is slow (about 13 MB/s on this pod, so the full-size
SDXL-Turbo, ~14 GB, took 17 minutes to load). Now:

- The server loads the **half-size fp16 files** (~7 GB), which is what runs on the
  GPU anyway. The first start after this change downloads them into the cache once.
- It **copies them to the container disk with parallel reads** before loading
  (`/root/lantern-sd/models`), and reuses that copy until the next pod restart.
  `sd.log` shows the copy speed. If there isn't room (it keeps 4 GB free) or
  anything goes wrong, it loads from the cache as before.
- `pod_sd_setup.sh` **skips pip** when its libraries are already installed in this
  container, so a restart doesn't reinstall ~3 GB of torch/CUDA wheels.

`LANTERN_SD_LOCAL=off` turns the local copy off; `LANTERN_SD_REINSTALL=1` forces a
fresh pip install.
