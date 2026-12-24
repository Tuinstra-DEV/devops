"""Rules for infra/authentik that must hold without starting it.

scripts/authentik-local-test.py proves the behaviour with Docker.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "infra" / "authentik"


def settings(name):
    """File content without comments."""
    text = (ROOT / name).read_text(encoding="utf-8")
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


class AuthentikContract(unittest.TestCase):
    def test_no_access_to_the_host(self):
        for name in ("compose.yml", "compose.local.yml"):
            text = settings(name)
            for forbidden in ("docker.sock", "privileged", "network_mode", "user: root", "cap_add"):
                self.assertNotIn(forbidden, text, name)
        self.assertNotIn("ports:", settings("compose.yml"))
        self.assertIn("127.0.0.1:", settings("compose.local.yml"))

    def test_images_are_pinned(self):
        images = re.findall(r"^\s*image: (.+)$", settings("compose.yml"), re.M)
        self.assertEqual(len(images), 2)
        for image in images:
            self.assertRegex(image, r"^\S+:[\w.-]+@sha256:[0-9a-f]{64}$")

    def test_every_container_has_a_memory_limit(self):
        self.assertEqual(len(re.findall(r"^    mem_limit: ", settings("compose.yml"), re.M)), 3)

    def test_secrets_come_from_outside(self):
        for name, value in re.findall(r"^(\w*(?:SECRET|PASSWORD)\w*)=(.*)$",
                                      settings(".env.example"), re.M):
            self.assertEqual(value, "", name)
        self.assertIn(".env", (ROOT / ".gitignore").read_text(encoding="utf-8").split())
        for path in (ROOT / "blueprints").glob("*.yaml"):
            for value in re.findall(r"client_secret: (.+)", settings(f"blueprints/{path.name}")):
                self.assertTrue(value.startswith("!Env "), path.name)

    def test_every_application_is_bound_to_a_group(self):
        for path in (ROOT / "blueprints").glob("*.yaml"):
            entries = settings(f"blueprints/{path.name}").split("\n  - model: ")
            applications = [e for e in entries if e.startswith("authentik_core.application\n")]
            for application in applications:
                key = re.search(r"^    id: (\S+)$", application, re.M).group(1)
                self.assertTrue(any(
                    e.startswith("authentik_policies.policybinding\n")
                    and f"target: !KeyOf {key}\n" in e and "group: !KeyOf " in e
                    for e in entries
                ), f"{path.name}: application without a group")

    def test_nobody_can_sign_up(self):
        for path in (ROOT / "blueprints").glob("*.yaml"):
            text = settings(f"blueprints/{path.name}")
            self.assertNotIn("designation: enrollment", text)
            self.assertNotIn("enrollment_flow", text)


if __name__ == "__main__":
    unittest.main()
