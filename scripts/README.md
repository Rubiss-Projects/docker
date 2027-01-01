# Host operations scripts

BEN-SERVER uses native Linux; the Pi has its own deployment context. Main-server
Compose operations use `native-deploy/compose.py` and its admitted host policy.

| Source | Current purpose |
| --- | --- |
| `native-deploy/` | Storage/image/network admission, mount guard, checkout permissions, HTTPS boot recovery and unused-image cleanup |
| `native-media-network/` | Host-networked Plex/Channels preparation and INPUT firewall |
| `native-host-network/` | Native Ethernet DNS configuration, retaining DHCP addressing and routes |
| `native-ups/` | Existing ordered UPS shutdown policy and reviewed recovery source |
| `deploy-changed-service-folders.sh` | Trusted main-push deployment for the native host and Pi |
| `kuma-maintenance.py` | Scoped Uptime Kuma maintenance around existing deployment/lifecycle operations |
| `sync-contribution-forks.py`, contribution-fork installer/units | Existing contribution repository synchronization |
| `check_image_pins.py` | Image pin validation used by CI |
| `runner-docker-*` | Runner Docker authentication guidance/examples |
| `test_*.py` | Focused coverage for the corresponding active operations |

The Windows watchdog, WSL memory collection, ETW diagnostic image, Windows
Compose bridge and retired maintenance-hook installer are removed. Their source
remains in Git history. Do not recreate these tasks or recurring backup jobs as
part of migration cleanup. Preserve the existing Lazywarden setup.
