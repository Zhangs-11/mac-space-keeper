# Mac Space Keeper

[简体中文](README.md) | [English](README.en.md)

A lightweight local macOS disk and memory maintenance tool powered by Python 3.9+ standard library and user-level `launchd`. By default, it only inspects available disk space and memory pressure and never uploads scan results.

## Inspect Your Machine

Ensure Xcode Command Line Tools are installed (`/usr/bin/python3 --version` works), then run from the repository directory:

```sh
/usr/bin/python3 -I keeper.py
/usr/bin/python3 -I keeper.py --preview
/usr/bin/python3 -I keeper.py --projects "$PWD"
```

- `--preview` inspects fixed cache paths and prints matching file counts and allocated bytes (APFS clones and concurrent writes affect actual reclaimed space).
- `--projects` only reports sizes of `node_modules`, `.next`, and `dist` under the specified directory. Project directories are never passed to automatic cleanup.

## Enable Scheduled Maintenance

Pick only one mode:

- **Monitor only** (logs status and requests macOS Notification Center alerts):

```sh
/usr/bin/python3 -B install.py monitor
```

- **Auto mode** (monitors and permanently deletes expired caches listed below; use monitor mode in offline environments):

```sh
/usr/bin/python3 -B install.py auto
```

| Tool | Scope |
| --- | --- |
| npm | Files in `~/.npm/_logs` matching npm debug log naming |
| pip | Hash-named responses & bodies in `~/Library/Caches/pip/http-v2` |
| Go | Hash-named build cache entries in `~/Library/Caches/go-build` |
| Homebrew | Digest-prefixed downloads in `~/Library/Caches/Homebrew/downloads` |
| uv | Invokes Homebrew-installed `uv cache prune` strictly on `~/.cache/uv` |

The first four require access, modification, and metadata change times to be older than 30 days, and skip symlinks, multi-hardlinks, cross-volume subdirectories, and files owned by other users. `uv` follows its own pruning rules. Active tool processes are detected and skipped without ever killing running tools.

## Schedule & Logs

- Checks once after login, then every 15 minutes. Requests memory alerts when two consecutive samples (10–25 min apart) show high pressure; tiered disk alerts below 50 GiB and 20 GiB (min 6-hour cooldown per alert type).
- Evaluates cleanup daily at 19:30 local time (always on Sundays; on other days only when free space is below 80 GiB). Missed sleep intervals coalesce to at most one attempt per calendar day, guarded by a single-instance lock.
- Retains the last 30 cleanup records in `~/Library/Application Support/mac-space-keeper/state.json`.

```sh
launchctl print "gui/$(id -u)/local.mac-space-keeper"
cat "$HOME/Library/Application Support/mac-space-keeper/state.json"
```

## Disable & Update

```sh
launchctl bootout "gui/$(id -u)/local.mac-space-keeper"
```

Move `~/Library/LaunchAgents/local.mac-space-keeper.plist` out of `LaunchAgents` in Finder to prevent loading on next login. Before updating, back up and move `~/Library/Application Support/mac-space-keeper/keeper.py` aside, then re-run `install.py`.

## Run Tests

Requires `npm` (runs `npm cache verify` in an isolated temp directory to generate real log fixtures). Covers scheduling, wake coalescing, process lock, safe cache deletion, link guards, and `launchd` plist generation:

```sh
/usr/bin/python3 -B -m unittest -v
```

## License

[MIT](LICENSE)
