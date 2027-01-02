#!/usr/bin/env python3
"""What the deploy and rollback program of Megafoon does, with a pretend Docker.

The pretend Docker keeps a "database" with the migrations it has seen. A version
is a compose file with one image; the name of that image says how it behaves.
"""

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
ROLE = REPO_ROOT / "infra/ansible/roles/production_megafoon"
PROGRAM = (ROLE / "templates/tuinstra-megafoon.j2").read_text(encoding="utf-8")
COMPOSE = (ROLE / "templates/compose.yml.j2").read_text(encoding="utf-8")
DEFAULTS = (ROLE / "defaults/main.yml").read_text(encoding="utf-8")
DIGEST = "@sha256:" + "a" * 64

FAKE_DOCKER = r"""#!/usr/bin/env bash
state="$(dirname "$0")"
echo "$*" >>"$state/calls"
if [[ "$1" == inspect ]]; then
  if [[ -f "$state/restarting" ]]; then echo x >>"$state/count"; echo "true $(wc -l <"$state/count")"; else echo 'true 0'; fi
  exit
fi
while [[ "$1" != --file ]]; do shift; done
file="$2"; version="$(sed -n 's/.*image: \(.*\)@.*/\1/p' "$file")"; shift 2
[[ "$1" == --profile ]] && shift 2
case "$1" in
  config) [[ "$2" != --images ]] || sed -n 's/.*image: //p' "$file" ;;
  ps) cat "$state/id" 2>/dev/null ;;
  up) cksum <"$state/../secret/instagram.env" >"$state/id"; rm -f "$state/restarting"; echo "$version" >"$state/runs"
      case "$version" in *unhealthy*) exit 1 ;; *restarting*) touch "$state/restarting" ;; esac
      [[ ! -f "$state/breaking" || "$(<"$state/breaking")" == "$version" ]] || exit 1 ;;
  stop|down) echo nothing >"$state/runs" ;;
  run)
    case "$*" in
      *' migrate')
        [[ "$version" != *badmigration* ]] || exit 1
        if [[ -f "$state/breaking" && "$(<"$state/breaking")" != "$version" ]]; then echo 'Database is too new' >&2; exit 1; fi
        if [[ "$version" == *breaking* && ! -f "$state/breaking" ]]; then
          echo "$version" >"$state/breaking"; echo 'applied: 009'; echo 'copy from before: /data/app.db.before-009'
        else echo 'applied: nothing'; fi ;;
      *' restore /data/app.db.before-009') [[ ! -f "$state/badcopy" ]] || exit 1; rm -f "$state/breaking" ;;
      *) exit 1 ;;
    esac ;;
esac
"""


@unittest.skipUnless(shutil.which("flock"), "needs flock from util-linux")
class DeployAndRollbackTest(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(tempfile.mkdtemp(prefix="megafoon-program-"))
        self.addCleanup(shutil.rmtree, self.base)
        for name in ("www", "docker", "data", "secret"):
            (self.base / name).mkdir()
        self.settings = self.base / "secret/instagram.env"
        self.settings.write_text("# nothing\n", encoding="utf-8")
        docker = self.base / "docker/docker"
        docker.write_text(FAKE_DOCKER, encoding="utf-8")
        docker.chmod(0o755)
        text = PROGRAM
        for old, new in (
            ("{{ production_megafoon_root | quote }}", f"'{self.base}/www'"),
            ("{{ production_megafoon_secret_root | quote }}", f"'{self.base}/secret'"),
            ("{{ (production_megafoon_data_root + '/data') | quote }}", f"'{self.base}/data'"),
            ("{{ production_megafoon_copy_max_days | int }}", "30"),
            ("readonly docker=/usr/bin/docker", f"readonly docker='{docker}'"),
            ("readonly settle_seconds=10", "readonly settle_seconds=0"),
            ("{% raw %}", ""),
            ("{% endraw %}", ""),
        ):
            self.assertIn(old, text)
            text = text.replace(old, new)
        self.assertNotIn("production_megafoon", text)
        self.program = self.base / "tuinstra-megafoon"
        self.program.write_text(text, encoding="utf-8")

    def run_program(self, *args: str) -> tuple[int, str]:
        done = subprocess.run(["bash", str(self.program), *args], text=True, capture_output=True, check=False)
        return done.returncode, done.stdout + done.stderr

    def deploy(self, version: str) -> tuple[int, str]:
        self.file("next").write_text(f"image: {version}{DIGEST}\n", encoding="utf-8")
        return self.run_program("deploy")

    def file(self, kind: str) -> Path:
        return self.base / "www" / ("compose.yml" if kind == "current" else f"compose.{kind}.yml")

    def assertRuns(self, version: str) -> None:
        self.assertEqual((self.base / "docker/runs").read_text().strip(), version)
        self.assertIn(version, self.file("current").read_text())
        self.assertFalse(self.file("old").exists())

    def test_install_update_and_go_back(self) -> None:
        code, out = self.deploy("one")
        self.assertEqual((code, "result=deployed" in out), (0, True), out)
        code, out = self.deploy("one")
        self.assertEqual((code, "result=unchanged" in out), (0, True), out)
        self.assertFalse(self.file("previous").exists())
        self.assertEqual(self.deploy("two")[0], 0)
        self.assertRuns("two")
        code, out = self.run_program("rollback")
        self.assertEqual((code, "result=rolled-back" in out), (0, True), out)
        self.assertRuns("one")
        self.assertEqual(self.run_program("rollback")[0], 66)

    def test_other_settings_for_the_same_version_are_told(self) -> None:
        self.deploy("one")
        self.deploy("two")
        self.settings.write_text("META_APP_ID=12345\n", encoding="utf-8")
        code, out = self.deploy("two")
        self.assertEqual((code, "result=restarted" in out), (0, True), out)
        self.assertIn("result=unchanged", self.deploy("two")[1])
        # The way back is still the version from before, not the same one with other settings.
        self.assertEqual(self.run_program("rollback")[0], 0)
        self.assertRuns("one")

    def test_nothing_stops_before_the_images_are_there(self) -> None:
        self.deploy("one")
        (self.base / "docker/calls").unlink()
        self.deploy("two")
        calls = (self.base / "docker/calls").read_text()
        order = [calls.index(words) for words in (" pull ", " stop ", " cli migrate", " up ")]
        self.assertEqual(order, sorted(order))

    def test_a_version_that_does_not_start_is_undone(self) -> None:
        for bad in ("unhealthy", "restarting", "badmigration"):
            with self.subTest(bad):
                self.deploy("one")
                code, out = self.deploy(bad)
                self.assertEqual((code, "result=reverted" in out), (70, True), out)
                self.assertRuns("one")

    def test_a_failed_update_keeps_the_way_back_of_the_last_good_one(self) -> None:
        self.deploy("one")
        self.deploy("breaking-two")
        self.deploy("breaking-unhealthy-three")
        self.assertRuns("breaking-two")
        self.assertEqual(self.run_program("rollback")[0], 65)
        self.assertRuns("breaking-two")
        code, out = self.run_program("rollback", "--restore-copy")
        self.assertEqual(code, 0, out)
        self.assertRuns("one")

    def test_a_broken_first_version_leaves_nothing(self) -> None:
        code, out = self.deploy("unhealthy")
        self.assertEqual((code, "result=failed" in out), (70, True), out)
        self.assertFalse(self.file("current").exists())
        self.assertEqual(self.deploy("one")[0], 0)
        self.assertEqual(self.run_program("rollback")[0], 66)

    def test_broken_after_a_breaking_migration_says_what_helps(self) -> None:
        self.deploy("one")
        code, out = self.deploy("breaking-unhealthy")
        self.assertEqual((code, "rollback --restore-copy" in out), (70, True), out)
        self.assertEqual((self.base / "docker/runs").read_text().strip(), "nothing")
        self.assertEqual(self.run_program("rollback", "--restore-copy")[0], 0)
        self.assertRuns("one")

    def test_a_copy_that_does_not_go_back_changes_nothing(self) -> None:
        self.deploy("one")
        self.deploy("breaking-two")
        (self.base / "docker/badcopy").touch()
        self.assertEqual(self.run_program("rollback", "--restore-copy")[0], 70)
        self.assertRuns("breaking-two")

    def test_a_deploy_that_was_cut_off_can_be_repeated(self) -> None:
        self.deploy("one")
        # Cut off after the file was replaced.
        self.file("current").rename(self.file("old"))
        self.file("current").write_text(f"image: two{DIGEST}\n", encoding="utf-8")
        self.assertEqual(self.run_program("rollback")[0], 70)
        self.assertEqual(self.deploy("two")[0], 0)
        self.assertRuns("two")
        self.assertIn("one", self.file("previous").read_text())

    def test_two_at_once_is_refused(self) -> None:
        self.deploy("one")
        with subprocess.Popen(["flock", str(self.base / "www/lock"), "sleep", "2"]):
            time.sleep(0.5)
            self.assertEqual(self.deploy("two")[0], 75)
        self.assertRuns("one")

    def test_only_pinned_images_and_known_words(self) -> None:
        self.file("next").write_text("image: one:latest\n", encoding="utf-8")
        self.assertEqual(self.run_program("deploy")[0], 65)
        for words in ((), ("stop",), ("rollback", "--force"), ("deploy", "now")):
            self.assertEqual(self.run_program(*words)[0], 64)

    def test_old_copies_go_and_everything_else_stays(self) -> None:
        data = self.base / "data"
        (self.base / "www/previous.copy").write_text("/data/app.db.before-007\n")
        for name, days in (("app.db", 90), ("app.db-wal", 90), ("app.db.worker-lock", 90), ("app.db.before-007", 28.1),
                           ("app.db.replaced-1", 40), ("app.db.replaced-1-wal", 40), ("app.db.before-008", 20)):
            (data / name).touch()
            moment = time.time() - days * 86400
            os.utime(data / name, (moment, moment))
        self.assertEqual(self.run_program("clean")[0], 0)
        self.assertEqual(sorted(p.name for p in data.iterdir()),
                         ["app.db", "app.db-wal", "app.db.before-008", "app.db.worker-lock"])
        self.assertFalse((self.base / "www/previous.copy").exists())


class ContractTest(unittest.TestCase):
    def test_every_running_container_is_limited_and_closed(self) -> None:
        shared, services = COMPOSE.split("\nservices:\n")
        blocks = dict(re.findall(r"^  (\w+):\n((?:    .*\n|\n|  #.*\n)+)", services.split("\nnetworks:\n")[0] + "\n", re.M))
        self.assertEqual(set(blocks), {"web", "worker", "render", "cli"})
        for name, block in blocks.items():
            whole = block + (shared if "<<: *megafoon" in block else "")
            for needed in ("read_only: true", "no-new-privileges:true", "- ALL", "mem_limit: ", "memswap_limit: ", "logging: "):
                self.assertIn(needed, whole, name)
        for forbidden in ("ports:", "docker.sock", "privileged", "cap_add", "user: root"):
            self.assertNotIn(forbidden, COMPOSE)
        files = {name: re.findall(r"/(\w+\.env)$", block, re.M) for name, block in blocks.items()}
        self.assertEqual(files, {"web": ["megafoon.env", "instagram.env"], "worker": ["instagram.env"], "render": [], "cli": []})
        self.assertNotIn(".env", shared)
        self.assertIn("internal: true", COMPOSE)

    def test_the_worker_knows_the_address_and_nothing_else_by_name(self) -> None:
        worker = COMPOSE.split("\n  worker:\n")[1].split("\n  render:\n")[0]
        settings = re.findall(r"^      ([A-Z_]+): (.+)$", worker, re.M)
        self.assertEqual(settings, [("RENDER_URL", "http://render:4502"), ("ORIGIN", "https://{{ production_megafoon_domain }}")])

    def test_the_page_for_when_it_is_away_needs_nothing_else(self) -> None:
        page = (ROLE / "files/megafoon-plat.html").read_text(encoding="utf-8")
        for address in re.findall(r"""(?:src|href)="([^"]*)"|url\("?([^)"]*)""", page):
            self.assertRegex("".join(address), r"^(data:|/app$)")
        self.assertNotRegex(page, r"@import|<script src|<link rel=\"stylesheet")
        self.assertEqual(re.findall(r"fetch\(\"([^\"]+)\"", page), ["/healthz"])
        # A picture that is forgotten would leave its place in the text.
        self.assertNotRegex(page, r"@[A-Z]+@")
        self.assertLess(len(page), 200_000)

    def test_memory_stays_within_the_total(self) -> None:
        total = int(re.search(r"memory_total: (\d+)", DEFAULTS).group(1))
        parts = [int(n) for n in re.findall(r"^  \w+: (\d+)$", DEFAULTS, re.M)]
        self.assertEqual(len(parts), 3)
        self.assertLessEqual(sum(parts), total)

    def test_no_secret_is_made_or_shown(self) -> None:
        tasks = "\n".join((ROLE / "tasks" / name).read_text(encoding="utf-8") for name in ("main.yml", "instagram.yml"))
        for maker in ("openssl", "password", "random"):
            self.assertNotIn(maker, tasks)
        for task in tasks.split("\n- name: ")[1:]:
            secret = ("oidc_secret_content", "oidc_client_secret", "megafoon.env", "instagram_content", "instagram_before_content",
                      "instagram_values", "instagram_old_key", "instagram.env.j2", "slurp")
            if any(word in task for word in secret):
                self.assertIn("no_log: true", task, task.splitlines()[0])


if __name__ == "__main__":
    unittest.main()
