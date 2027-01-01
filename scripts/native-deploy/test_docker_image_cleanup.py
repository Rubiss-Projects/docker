"""Exercise native unused-image cleanup retention and policy protection without live Docker."""

import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import time
import unittest


SCRIPT = Path(__file__).with_name("docker-image-cleanup.sh")
IMG_ACTIVE = "sha256:" + "1" * 64
IMG_POLICY = "sha256:" + "2" * 64
IMG_OLD = "sha256:" + "3" * 64
IMG_NEW = "sha256:" + "4" * 64


@unittest.skipIf(os.name == "nt", "Native cleanup requires POSIX bash")
class NativeImageCleanupTests(unittest.TestCase):
    def run_cleanup(self, *, policy_text: str | None, state_lines: list[str], retention_hours: int = 168):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            removed_log = root / "removed.log"
            state_home = root / "state"
            state_file = state_home / "docker-image-cleanup" / "unused-images.tsv"
            state_file.parent.mkdir(parents=True)
            if state_lines:
                state_file.write_text("\n".join(state_lines) + "\n", encoding="utf-8")

            policy_path = root / "native-policy.json"
            if policy_text is not None:
                policy_path.write_text(policy_text, encoding="utf-8")

            mock_docker = bin_dir / "docker"
            mock_docker.write_text(
                f"""#!/usr/bin/env bash
set -euo pipefail
case "$1 $2" in
  "container ls")
    printf 'cid-active\\n'
    ;;
  "container inspect")
    printf '%s\\n' '{IMG_ACTIVE}'
    ;;
  "image ls")
    printf '%s\\n' '{IMG_ACTIVE}' '{IMG_POLICY}' '{IMG_OLD}' '{IMG_NEW}'
    ;;
  "image inspect")
    if [[ "$5" == "{IMG_OLD}" ]]; then
      printf 'vendor/old:1.0.0\\n'
    fi
    ;;
  "image rm")
    shift 2
    printf '%s\\n' "$*" >> '{removed_log}'
    ;;
  *)
    echo "Unexpected docker call: $*" >&2
    exit 99
    ;;
esac
""",
                encoding="utf-8",
            )
            mock_docker.chmod(mock_docker.stat().st_mode | stat.S_IXUSR)

            env = os.environ | {
                "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
                "XDG_STATE_HOME": str(state_home),
                "DOCKER_DEPLOY_LOCK_DIR": str(root / "deploy.lock.d"),
                "DOCKER_NATIVE_POLICY_PATH": str(policy_path),
                "DOCKER_UNUSED_IMAGE_RETENTION_HOURS": str(retention_hours),
            }
            result = subprocess.run(["bash", str(SCRIPT)], env=env, text=True, capture_output=True)
            removed = removed_log.read_text(encoding="utf-8").splitlines() if removed_log.exists() else []
            remaining_state = state_file.read_text(encoding="utf-8").splitlines() if state_file.exists() else []
            return result, removed, remaining_state

    def test_retains_active_policy_and_recent_images_while_removing_expired_unused(self):
        expired = int(time.time()) - 200 * 3600
        policy = json.dumps({
            "stacks": {
                "ark": {"services": {"server": {"image": {"local": IMG_POLICY}}}},
            }
        })
        result, removed, remaining_state = self.run_cleanup(
            policy_text=policy,
            state_lines=[f"{IMG_OLD}\t{expired}", f"{IMG_POLICY}\t{expired}"],
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(removed, ["vendor/old:1.0.0"])
        recorded_ids = [line.split("\t")[0] for line in remaining_state]
        self.assertEqual(recorded_ids, [IMG_NEW])

    def test_invalid_policy_aborts_before_removing_any_images(self):
        expired = int(time.time()) - 200 * 3600
        result, removed, _state = self.run_cleanup(
            policy_text="{not valid json",
            state_lines=[f"{IMG_OLD}\t{expired}"],
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unable to read native policy", result.stderr)
        self.assertEqual(removed, [])


if __name__ == "__main__":
    unittest.main()
