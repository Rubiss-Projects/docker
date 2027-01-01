# Pi Docker Socket Proxy

Read-only Docker socket proxy for `ben-pi` (`192.168.50.216`), replacing the legacy unauthenticated `dockerd` TCP listener (`0.0.0.0:2375`).

## Purpose

Homepage on BEN-SERVER (`homepage/config/docker.yaml`) queries `ben-pi` to display Pi container status badges. This proxy exposes only `GET /containers/*` and `GET /info` (`POST=0`, `ALLOW_START=0`, `ALLOW_STOP=0`, `ALLOW_RESTARTS=0`) on LAN port `192.168.50.216:23750`.

## Network Isolation Exception

`pi/socket-proxy` is intentionally **not** attached to `proxynet`:
- `ben-pi` does not run SWAG or a shared `proxynet` external network (every `pi/*` Compose stack uses host networking or its own Compose default network).
- Keeping the Docker socket proxy off shared container networks matches BEN-SERVER's `socket-proxy` isolation model and prevents other containers on `ben-pi` from reaching the proxy over a shared bridge.

## Cutover Status

- `pi/socket-proxy` serves read-only Docker metadata on `192.168.50.216:23750`.
- `homepage/config/docker.yaml` uses `192.168.50.216:23750`.
- The retired `pi/scripts/setup_docker_api.sh` helper has been removed.
- On `ben-pi` (requires `sudo` approval), ensure `"tcp://0.0.0.0:2375"` is removed from `/etc/docker/daemon.json` and `docker.service` is restarted so port `2375` is closed.
