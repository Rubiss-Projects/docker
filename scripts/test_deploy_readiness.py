"""Exercise generic post-deploy readiness verification without live Docker."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("deploy-changed-service-folders.sh")


@unittest.skipIf(os.name == "nt", "requires POSIX bash")
class DeployReadinessTests(unittest.TestCase):
    def run_readiness(self, stack: str, *, containers: list[tuple[str, str, str]]) -> subprocess.CompletedProcess:
        source = SCRIPT.read_text().rsplit('main "$@"', 1)[0]
        container_ids = "\n".join(cid for cid, _name, _state in containers)
        name_cases = "\n".join(
            f'      "{cid}") printf "/%s\\n" "{name}" ;;' for cid, name, _state in containers
        )
        state_cases = "\n".join(
            f'      "{name}") printf "%s\\n" "{state}" ;;' for _cid, name, state in containers
        )
        harness = f'''
compose() {{
  if [[ "$*" == "ps -a -q" ]]; then
    printf '%s\\n' "{container_ids}"
    return 0
  fi
}}
docker() {{
  if [[ "$1" == "inspect" && "$2" == "-f" && "$3" == "{{{{.Name}}}}" ]]; then
    case "$4" in
{name_cases}
    esac
    return 0
  fi
  if [[ "$1" == "inspect" && "$2" == "-f" && "$3" == *"State.Status"* ]]; then
    case "$4" in
{state_cases}
    esac
    return 0
  fi
}}
sleep() {{ SECONDS=$((SECONDS + 200)); }}
verify_stack_readiness "{stack}"
'''
        with tempfile.TemporaryDirectory() as root:
            Path(root, stack).mkdir()
            env = dict(os.environ, DOCKER_REPO_DIR=root, DOCKER_DEPLOY_SCOPE="main")
            return subprocess.run(
                ["bash"],
                input=source + harness,
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )

    def test_generic_stack_waits_for_every_container_to_be_healthy(self):
        result = self.run_readiness(
            "bitwarden",
            containers=[
                ("cid-db", "bitwarden-db-1", "running|healthy|0"),
                ("cid-app", "bitwarden", "running|healthy|0"),
            ],
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Container bitwarden-db-1 is ready", result.stdout)
        self.assertIn("Container bitwarden is ready", result.stdout)

    def test_generic_stack_accepts_running_container_without_healthcheck(self):
        result = self.run_readiness(
            "unpackerr",
            containers=[("cid-1", "unpackerr", "running|none|0")],
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Container unpackerr is ready", result.stdout)

    def test_generic_stack_fails_when_container_is_unhealthy(self):
        result = self.run_readiness(
            "sonarr",
            containers=[("cid-1", "sonarr", "running|unhealthy|0")],
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Timed out waiting for sonarr readiness", result.stdout)

    def test_generic_stack_fails_when_container_exited(self):
        result = self.run_readiness(
            "radarr",
            containers=[("cid-1", "radarr", "exited|none|1")],
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Timed out waiting for radarr readiness", result.stdout)

    def test_generic_stack_fails_when_no_containers_exist(self):
        result = self.run_readiness("ghost", containers=[])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("has no Compose containers after deploy", result.stdout)


if __name__ == "__main__":
    unittest.main()
