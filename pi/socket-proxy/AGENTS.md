# Pi Docker Socket Proxy

Read-only Docker socket proxy for `ben-pi` (`192.168.50.216`), replacing the legacy unauthenticated `dockerd` TCP listener (`0.0.0.0:2375`).

## Purpose

Homepage on BEN-SERVER (`homepage/config/docker.yaml`) queries `ben-pi` to display Pi container status badges. This proxy exposes only `GET /containers/*` and `GET /info` (`POST=0`, `ALLOW_START=0`, `ALLOW_STOP=0`, `ALLOW_RESTARTS=0`) on LAN port `192.168.50.216:23750`.

## Zero-Downtime Cutover from Raw TCP 2375

1. Start this stack on `ben-pi`:
   ```bash
   cd /home/rubiss/docker/pi/socket-proxy
   docker compose up -d
   curl -fsS http://192.168.50.216:23750/_ping
   ```
2. Update `homepage/config/docker.yaml` on `main` (`pi-docker.port: 23750`) and confirm Homepage displays Pi container statuses.
3. On `ben-pi` (requires `sudo` approval), remove `"tcp://0.0.0.0:2375"` from `/etc/docker/daemon.json`, reload/restart Docker, and verify port `2375` is no longer listening.
4. Remove the retired `pi/scripts/setup_docker_api.sh` script in a follow-up PR and register `socket-proxy` under `ben-pi` in Homelable.
