# HTML Server

Self-hosted HTML, Markdown, and notebook publishing service (<https://github.com/lawwu/html-server>) hosted at <https://pages.benlawson.dev/>.

## Architecture

- Routed publicly via Cloudflare Tunnel (`pages.benlawson.dev` -> `https://swag:443`) and SWAG (`swag/config/nginx/proxy-confs/pages.subdomain.conf`) to `http://html-server:8765` on `proxynet`.
- Runs as UID/GID `1000:1000` (`node`) with dropped capabilities and no published host ports.
- Stores SQLite state, backups, and container CLI login in `./data` (`/data` inside the container). Create `/srv/Docker/html-server/data` owned by `1000:1000` before native policy admission.
- Deploy only through `scripts/native-deploy/compose.py` after admitting `html-server` in `/etc/docker-ops/native-policy.json`.

## Operations

- Create an admin user (token printed once):
  ```sh
  docker exec html-server html-server create-user <username> --admin
  ```
- Rotate a user's token:
  ```sh
  docker exec html-server html-server reset-token <username>
  ```
- Take a hot SQLite backup (keeps the newest 14):
  ```sh
  docker exec html-server html-server backup --keep 14
  ```
