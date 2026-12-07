# Tracearr

Tracearr is the Plex monitoring and playback-history service. The previous monitoring service was retired after its history and policies were migrated.

- URL: https://tracearr.benlawson.dev/
- App: `tracearr:3000`; loopback maintenance access: `127.0.0.1:3040`.
- Plex: `http://plex:32400`. No external history-import service is required for normal operation.
- Health: `/health`. Homepage and Uptime Kuma use the internal Docker URL.
- Deploy from `/srv/Docker` using `python3 -B scripts/native-deploy/compose.py --stack tracearr -- ...`; preserve the admitted native volumes and settings.
- Credentials are in git-crypt protected `.env.secret`. The owner's Plex account is linked with login enabled; use Sign in with Plex. The initial local username was `admin`, but Plex login synchronizes it to the Plex username. Local login by the owner's email remains available with `TRACEARR_ADMIN_PASSWORD`. Homepage uses `TRACEARR_API_KEY`.
- The database uses the restored `tracearr_tracearr_postgres` native Docker volume. Never remove or replace it during updates.
- Redis persists in `tracearr_redis_data`; the app uses `tracearr_backups` for its existing backup directory. Preserve these external native volumes and their UID 999/1001 ownership during updates.
- Back up the database using Tracearr's backup feature or `pg_dump`; copying the repository alone does not back up the database. Export generated backup archives from `tracearr_backups` to protected host/off-host storage: a backup volume on the same Docker disk is not independent protection. Cold Redis backups must include the entire current volume, RDB and multipart AOF/manifest after the app and Redis stop cleanly. Preserve the secret overlay with backups.
- TimescaleDB and Redis start before the app through health-gated Compose dependencies. Deployment ensures Plex is ready before Tracearr and prioritizes Tracearr immediately after the critical startup chain. Plex restarts do not force a Tracearr database restart; Tracearr reconnects automatically.
- TimescaleDB follows `pg18@sha256:...` so weekly updates retain PostgreSQL major 18. The deploy helper calls `upgrade-database.sh` after pulling: before a changed Tracearr app image, changed database image, or pending extension migration, it saves a checked `pg_dump` archive in the runner's `${XDG_STATE_HOME:-$HOME/.local/state}/docker-backups/tracearr` (override with `DOCKER_TRACEARR_BACKUP_DIR`). When the database image or extensions change, it also stops the app, waits for the new database, and upgrades both Timescale extensions. A failure stops deployment before the app resumes. Keep these backups and arrange off-host retention; do not delete them automatically. A manual Compose-only image upgrade must perform the same backup and extension migration steps.
- The Windows watchdog and nightly restart are retired. Native deployment and existing UPS recovery preserve the accepted application identities and startup ordering.
- Tautulli history was imported on 2026-09-18 (job 1): 8,518 new records, zero skipped, zero errors. All 8,518 records also completed stream-detail enrichment with zero failures. Check import status before starting another run.
- Retirement reconciliation (job 2) updated one existing record, skipped 8,517 duplicates, and reported zero errors. The retired service's data and credentials are preserved under the ignored `backups/retired/` directory; its import URL/key have been cleared from Tracearr.
- The **No 4K transcodes** policy was removed through the Tracearr API on 2026-11-12 after owner-approved testing on native BEN-SERVER. Do not recreate the former blanket video-transcode stopper during maintenance. Existing notification automations remain unchanged.
- Native 4K validation: the RTX 2070 used NVDEC, NVENC and CUDA HDR-to-SDR tone mapping for 4K HEVC to 1080p H.264. Four-minute samples from approximately 28 Mbps and 71 Mbps sources, including burned-in PGS subtitles on the latter, completed in 52–53 seconds (4.5–4.6× playback speed); all output video samples decoded successfully. This validates representative server-side transcodes, not remote-network performance or capacity for multiple simultaneous 4K streams.
- Tracearr 2.5.1 includes the upstream fix for refreshing historical aggregates after stream-detail enrichment. The manual **Full aggregate rebuild** workaround was needed on 2.4.0. Do not enqueue a duplicate maintenance task.

When the database is stopped, the upgrade helper starts its existing image for the logical backup. If its container was removed, the helper first archives the existing PostgreSQL 18 volume without starting PostgreSQL, then creates the database container. Missing or empty database volumes fail closed; restoring or bootstrapping this existing service requires deliberate state preparation.

## Seerr books-fork compatibility

Our Seerr fork returns book requests alongside movie/TV requests. Tracearr through 3.3.0 still rejects the entire response when it encounters a book. `patch-seerr-books.mjs` skips explicit book/audiobook rows and preserves the raw page length so mixed or all-book pages do not truncate movie/TV synchronization. Books themselves are not imported. Missing-request cleanup stays conservative when the remote total includes books. The reviewed module hashes support 2.7.1, 2.8.3, 3.1.1, 3.1.7, 3.2.1, and 3.3.0. The 3.1.1 image ships byte-identical Seerr client and sync modules to 2.8.3, including the conservative missing-request cleanup guard.

The image entrypoint is retained. The startup command verifies exact upstream module hashes and applies the patch before starting the app; repeat starts verify the exact patched output. A changed upstream module fails startup instead of silently applying an incompatible patch. Before updating the Tracearr image, review/remove the patch as appropriate and run `test-seerr-books.mjs` in the proposed image. PR validation runs this compatibility check automatically.

## Local-login compatibility

`patch-login-case.mjs` addresses mixed-case stored staff identifiers in the pinned
3.1.3 through 3.3.0 images without rewriting accounts or credentials. The default Compose source
does not opt in; the accepted native policy must explicitly admit its startup
command and read-only bind before activation. `compose.login-compat.yml` describes
those field changes for isolated preparation. See [LOGIN-COMPAT.md](LOGIN-COMPAT.md)
for admission and validation. PR validation tests both compatibility patches
against the pinned image.
