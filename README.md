# TreeMC Discord Workspace

A production-ready Discord bot that lets trusted private-server administrators provision temporary Linux workspaces for Discord users.

Each deployment creates:

- A dedicated workspace under `sessions/<USER_ID>/<INSTANCE>/`
- A per-user `home`, `files`, and `logs` directory
- A dedicated `sshx` collaborative terminal session
- Automatic expiration and cleanup

This project is intentionally lightweight. It is **not** a VPS platform, **not** a container orchestrator, and **not** a security sandbox. It is designed only for trusted users in private Discord servers.

## Overview

TreeMC Discord Workspace provisions temporary Linux workspaces for Discord users. Each user can now have multiple independent workspace instances, each with its own `sshx` process, filesystem path, metadata, and expiration. Admins control the full lifecycle through slash commands. The bot creates the folder structure, starts `sshx`, stores metadata in SQLite, DMs the target user their connection details, and removes expired deployments on a background timer.

## Features

- Admin-only slash commands with strict `owner_ids` checks
- Multiple independent workspaces per Discord user
- Persistent SQLite state in `database.db`
- Per-instance metadata in `sessions/<USER_ID>/<INSTANCE>/metadata.json`
- Per-instance SSHX session management with PID and URL tracking
- Automatic expiration cleanup
- Graceful SSHX shutdown with `SIGINT`, `terminate()`, then `kill()`
- Lightweight restricted shell wrapper
- Rotating application logs
- Linux-first design compatible with VPS hosts, Railway, and GitHub Codespaces

## Installation

### Requirements

- Python 3.12+
- A Discord bot token
- `sshx` installed and available in `PATH`, or configured via `config.json`
- Linux shell availability such as `/bin/bash`

### Clone And Install

```bash
git clone <your-repository-url>
cd TreeMC-VPS-Bot
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Install SSHX

On Linux and Codespaces:

```bash
curl -sSf https://sshx.io/get | sh
```

Or point `config.json` at a custom binary path:

```json
{
    "sshx_binary": "/usr/local/bin/sshx"
}
```

### Configure The Bot

Edit `config.json`:

```json
{
    "token": "",
    "owner_ids": [
        1396473108495466506
    ],
    "storage": "sessions",
    "cleanup_interval": 60,
    "session_timeout": 3600,
    "max_servers_per_user": 4,
    "sshx_binary": "sshx",
    "plans": {
        "default": {
            "duration": 3600,
            "max_servers": 4
        }
    }
}
```

You can also leave `"token"` empty and provide `DISCORD_TOKEN` as an environment variable.

### Run

```bash
python bot.py
```

## Railway Deployment

This repository runs as a normal Python process and does not require Docker.

Recommended Railway setup:

1. Create a new service from this repository.
2. Set `DISCORD_TOKEN` in Railway variables, or update `config.json`.
3. Ensure `sshx` is available in the runtime image.
4. Mount persistent storage if you want `sessions/` and `database.db` to survive redeploys.
5. Start the service with:

```bash
python bot.py
```

Important Railway note:

- Without persistent storage, session state and workspaces are ephemeral.
- The bot still runs, but restarts will lose filesystem-backed workspaces.

## Configuration

`config.json` keys:

- `token`: Discord bot token, optional if `DISCORD_TOKEN` is set
- `owner_ids`: Discord user IDs allowed to run any slash command
- `storage`: Base directory for all user workspaces
- `cleanup_interval`: Background cleanup interval in seconds
- `session_timeout`: Default session timeout in seconds
- `max_servers_per_user`: Maximum number of workspace instances each Discord user may have
- `sshx_binary`: SSHX executable or absolute binary path
- `plans.default.duration`: Default workspace lifetime in seconds
- `plans.default.max_servers`: Default plan limit

## Commands

All commands are admin-only and return ephemeral responses.

- `/deploy @user [instance]`: Create a new workspace instance, or return the named one if it already exists
- `/start @user [instance]`: Start SSHX again for an existing workspace instance
- `/stop @user [instance]`: Stop SSHX and keep the workspace intact
- `/restart @user [instance]`: Restart SSHX and DM the user a fresh session link
- `/delete @user [instance]`: Stop SSHX, remove the workspace, and delete database rows
- `/info @user [instance]`: Show detailed deployment state including the SSHX URL
- `/list`: Show every deployment with status, creation, expiration, and workspace path

## Architecture

Core modules:

- `bot.py`: Startup, command registration, sync, and background cleanup loop
- `config.py`: Typed configuration loading and validation
- `database.py`: SQLite schema and CRUD layer
- `session_manager.py`: Workspace lifecycle orchestration
- `sshx_manager.py`: SSHX process creation, monitoring, URL capture, and shutdown
- `restricted_shell.py`: Trusted-user shell wrapper with command logging and blocklist checks
- `commands/`: Individual slash command modules
- `utils/`: Logging, permissions, helpers, and service container utilities
- `models/`: Dataclasses for user, deployment, and session records

## Workspace System

Every workspace instance gets its own isolated directory:

```text
sessions/
    USER_ID/
        INSTANCE/
            home/
            files/
            logs/
            metadata.json
```

Design rules:

- Process `cwd` is always `sessions/<USER_ID>/<INSTANCE>/home`
- `HOME`, `USER`, and `SHELL` are set for each workspace session
- The restricted shell prevents obvious host-management commands
- Commands are logged to `sessions/<USER_ID>/<INSTANCE>/logs/commands.log`
- SSHX output is logged to `sessions/<USER_ID>/<INSTANCE>/logs/sshx.log`

## Database Schema

SQLite database file:

- `database.db`

Tables:

- `Users`: Known Discord users and assigned plans
- `Deployments`: Workspace and runtime deployment state
- `Sessions`: Active or last-known SSHX process state
- `Plans`: Plan duration and max-server limits
- `Expiration`: Expiration timestamps for cleanup

## Logging

Rotating logs are stored in `logs/`:

- `bot.log`: General application lifecycle events
- `deploy.log`: Workspace and SSHX deployment activity
- `commands.log`: Admin slash command usage
- `errors.log`: Unhandled exceptions and failures

Per-user logs are stored in `sessions/<USER_ID>/logs/`.

## Troubleshooting

### `RuntimeError: Discord token is missing`

- Set `token` in `config.json`, or export `DISCORD_TOKEN`

### `Failed to deploy workspace`

- Verify `sshx` is installed and executable
- Verify the host has a working shell such as `/bin/bash`
- Check `logs/deploy.log` and `sessions/<USER_ID>/logs/sshx.log`

### User did not receive a DM

- The bot still provisions the workspace
- The target user may have DMs disabled
- Use `/info @user` as an owner to inspect the active session state

### Existing deployments do not reconnect after a restart

- Confirm the host filesystem persisted `sessions/` and `database.db`
- Confirm `sshx` still exists at the configured path

## Known Limitations

- This is not a security boundary or hardened sandbox
- Trusted users can still run normal shell commands inside their assigned workspace
- Railway requires persistent storage for durable workspaces
- The restricted shell blocks obvious destructive commands, not every dangerous pattern
- `sshx` behavior depends on the external binary and network availability
- Windows hosts are not the primary target for workspace execution; Linux is recommended

## Security Notice

This project is designed only for trusted private servers.

It does **not** provide:

- container isolation
- VM isolation
- user namespace isolation
- rootless sandboxing
- kernel-level confinement

Do not offer this bot to untrusted users. Do not treat the restricted shell as a hard security boundary.

## Contribution Guide

1. Fork the repository.
2. Create a feature branch.
3. Keep changes typed, documented, and production-oriented.
4. Test on Linux with a real `sshx` binary before opening a pull request.
5. Submit a pull request with a clear description and reproduction steps for any fix.

## MIT License

This repository is licensed under the [MIT License](LICENSE).
