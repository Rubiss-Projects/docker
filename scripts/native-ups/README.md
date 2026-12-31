# Native UPS shutdown guard

This is the source for the guard running on the native Linux server. BEN-PI now
owns the UPS USB data cable and serves `qnapups`. Both native guard units load
`/etc/nut/native-ups.env`, which selects `NATIVE_UPS_HOST=192.168.50.216`.
The guard authenticates this endpoint using the dedicated CA and STARTTLS.
See [Pi ownership](PI-HANDOFF.md) and [NAS cascade preparation](CASCADE.md).
The historical
`nas-migration-ups` unit and state-directory names remain unchanged.

The guard waits 30 seconds after confirmed on-battery status before draining
running containers and requesting normal OS poweroff. Low battery while on
battery, forced shutdown, or confirmed UPS-off status trigger the critical path.
A confirmed return to utility power clears the battery deadline. Communication
loss alone does not admit shutdown; loss after a known battery event preserves
its deadline. A boot-bound, exclusive intent prevents competing shutdowns.
Failures draining applications still lead to an ordinary OS shutdown request.

BEN-SERVER, the gaming PC and NAS are network clients of BEN-PI; keep the NUT
listener restricted to admitted clients. Computer guards require verified TLS;
the NAS uses its vendor NUT client on the restricted LAN. Native Telegraf supplies read-only UPS telemetry
to the existing APC dashboard and Grafana alerts. The old UPS exporters are
retired. This guard does not control UPS outlets or start Docker containers;
the separate previous-boot restore unit is described below.

## Current deployment acceptance

For the existing host, first compare the repository policy, tests and unit with
the deployed files under `/usr/local/lib/nas-migration/` and
`/etc/systemd/system/nas-migration-ups.service`. The source promotion is accepted
only when their content matches, the unit remains enabled/active, the current
observation reports online power, and the decision tests pass. Line-ending
normalization can be compared separately from executable policy content.

An exact source match needs no service restart or application interruption.
Keep the existing state directory and any shutdown intent. Reconcile a retained
intent before starting another guard. The owner waived a physical outage test;
decision tests and online observations do not claim an exercised poweroff.

## Rebuild on a replacement native host

Use these commands only as part of the replacement host's admitted bootstrap,
after its Pi TLS trust and trusted-client access are verified.
Follow the [Pi collector configuration](PI-HANDOFF.md), preserving the existing
shutdown policies. Before enabling either unit, create the root-controlled
`/etc/nut/native-ups.env` with `NATIVE_UPS_HOST=192.168.50.216`. The Python default is
the old NAS endpoint for handoff compatibility; it is not the current deployment.

```sh
sudo install -d -m 755 /usr/local/lib/nas-migration
sudo install -m 644 native_ups_guard.py test_native_ups_guard.py /usr/local/lib/nas-migration/
cd /usr/local/lib/nas-migration
python3 -B -m unittest -v test_native_ups_guard
sudo env NATIVE_UPS_HOST=192.168.50.216 python3 -B native_ups_guard.py --observe
sudo install -m 644 /path/to/checkout/scripts/native-ups/nas-migration-ups.service /etc/systemd/system/
sudo systemd-analyze verify /etc/systemd/system/nas-migration-ups.service
sudo systemctl daemon-reload
sudo systemctl enable --now nas-migration-ups.service
```

Run the first install command from this source directory; replace the explicit
checkout path for the unit. The service uses root to request ordered container
drain and normal shutdown. Its systemd restrictions leave only its private
state directory writable. Review a policy or endpoint change before installing
different bytes on an active host.

CI runs the pure decision tests on Linux. They exercise utility power, battery
timing, critical flags, invalid/conflicting data and loss of status after a
battery event without invoking application drain or poweroff.

## Recover after a protective shutdown

The November 11 voltage event exposed Docker's `unless-stopped` behavior:
containers explicitly drained by the guard stay stopped on the next boot.
The guard now records the running Compose container IDs, image IDs and ownership
in its private state directory before draining. Failure to record recovery state
still allows the existing protective shutdown to proceed.

`nas-migration-ups-restore.service` runs once after Docker starts and before the
HTTPS startup helper. It requires a previous-boot manifest, confirmed utility
power (waiting up to 60 seconds initially and 30 seconds on per-container
rechecks for transient boot-time link flaps or driver startup delays while
immediately holding on battery/critical status, TLS verification errors, or a
current-boot shutdown intent), unchanged container/image/Compose identities, and
native mount/policy admission for every affected project. It starts only the
saved stopped IDs (ordering regular services before `uptime-kuma` and `swag`),
checks utility power again before each start, continues past individual
container start failures so one broken container cannot strand unrelated
services, and records completion only when every saved container is running.
Missing or changed identities hold recovery for operator
reconciliation; partial start failures retain the pending manifest and exit
non-zero so operators can inspect and rerun recovery after fixing the failing
container. Dormant stacks and unmanaged temporary containers are excluded.

Pending identities survive a second outage during partial recovery. A new
shutdown intent on the current boot holds further starts, including if utility
power returns before the requested shutdown finishes. The unit preserves the
media mount's admitted access mode inside its sandbox; admission still verifies
the exact NFS source, mount options and directory access.
The deployment account's home is read-only, allowing its installed Compose
plugin and Docker configuration to be read during admission without permitting
home-directory writes.

Install the reviewed `native_ups_restore.py` beside `native_ups_guard.py` in
`/usr/local/lib/nas-migration/`, and install the new restore unit in
`/etc/systemd/system/`. Validate with `systemd-analyze verify`, reload systemd and
enable the restore unit. Promote the reviewed guard only while utility power
is confirmed and its observation has no active battery deadline. Preserve all
existing state and shutdown intents. The new unit has no periodic timer or
restart loop. The owner-waived physical outage test remains waived; unit and
identity/admission checks must not claim an exercised outage.

