#!/usr/bin/env python3
"""The whole role production_megafoon on a pretend Sanctuary, mostly to see what it does with the settings for Instagram.

Run by hand after a change to the role: it needs Docker, Ansible and about five minutes. The Megafoon in it is a
pretend one, every value is made up on the spot, and nothing goes near the real Sanctuary or Instagram.
"""

import base64
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile

REPO_ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("sanctuary", REPO_ROOT / "scripts/sanctuary-proxy-local-test.py")
sanctuary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sanctuary)
sanctuary.NAME = NAME = "megafoon-role-test"
inside, check, until, run = sanctuary.inside, sanctuary.check, sanctuary.until, sanctuary.run

REGISTRY = "registry:3"
SECRETS = "/etc/tuinstra/megafoon"
NAMES = {"META_APP_ID": "meta-app-id", "META_APP_SECRET": "meta-app-secret", "META_CONFIG_ID": "meta-config-id", "ACCESS_KEY": "access-key"}

# Answers to every `node ...` that the role and its program ask for.
NODE = r'''#!/usr/bin/env python3
import http.server, os, sys, time
words = " ".join(sys.argv[1:])
if "--eval" in words: sys.exit(0)
if "cli.mjs migrate" in words: print("applied: nothing"); sys.exit(0)
if "main.mjs" in words: time.sleep(10**6)
class Web(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b'{"ok":true,"worker":"ok"}')
    def log_message(self, *_): pass
http.server.ThreadingHTTPServer(("", 3000), Web).serve_forever()
'''
DOCKERFILE = f"FROM {sanctuary.PYTHON}\nRUN apk add -q --no-cache bash\nCOPY --chmod=755 node /usr/local/bin/node\nUSER 10001:10001\nHEALTHCHECK --interval=5s CMD true\nCMD [\"node\", \"web\"]\n"
# There is no systemd in a container. The timer is not what this is about.
SYSTEMCTL = """#!/bin/sh
case "$*" in *show*) printf 'LoadState=loaded\\nActiveState=active\\nUnitFileState=enabled\\n' ;; *is-enabled*) echo enabled ;; *is-active*) echo active ;; esac
"""
PLAY = """
- hosts: all
  gather_facts: true
  roles: [production_megafoon]
"""
VERIFY = """
- hosts: all
  gather_facts: true
  tasks:
    - ansible.builtin.import_role: {name: production_megafoon, tasks_from: verify}
"""


def made_up():
    return {"META_APP_ID": str(secrets.randbelow(9 * 10**15) + 10**15), "META_APP_SECRET": secrets.token_hex(16),
            "META_CONFIG_ID": str(secrets.randbelow(9 * 10**15) + 10**15), "ACCESS_KEY": base64.b64encode(secrets.token_bytes(32)).decode()}


class Role:
    def __init__(self, temp, image):
        self.temp, self.shown = temp, ""
        self.values = {"production_megafoon_image": image, "production_megafoon_render_image": image, "production_megafoon_domain": "megafoon.example.test",
                       "production_megafoon_certificate": "npm-1", "production_megafoon_down_page": str(sanctuary.PAGE)}

    def deploy(self, refused=False, what=PLAY):
        play = self.temp / "play.yml"
        play.write_text(what, encoding="utf-8")
        # As talkative as it gets, because a secret may not be in there either.
        done = subprocess.run(
            ["ansible-playbook", "-vvv", "--diff", "--inventory", f"{NAME},", "--connection", "community.docker.docker", "--extra-vars", json.dumps(self.values), str(play)],
            env={**os.environ, "ANSIBLE_ROLES_PATH": str(REPO_ROOT / "infra/ansible/roles"), "ANSIBLE_LOCALHOST_WARNING": "False"},
            text=True, capture_output=True, check=False)
        out = done.stdout + done.stderr
        self.shown += out
        if (done.returncode != 0) != refused:
            raise SystemExit(out[-6000:])
        return out


def put(values):
    for name, value in values.items():
        inside(f"umask 077; cat >{SECRETS}/{NAMES[name]}", stdin=value + "\n")


def containers():
    return {name: inside(f"docker inspect --format '{{{{.Id}}}}' megafoon-{name}-1").strip() for name in ("web", "worker", "render")}


def environment(name):
    lines = inside(f"docker inspect --format '{{{{range .Config.Env}}}}{{{{println .}}}}{{{{end}}}}' megafoon-{name}-1").split("\n")
    return dict(line.split("=", 1) for line in lines if "=" in line)


def has(name):
    return {key: value for key, value in environment(name).items() if key in NAMES}


def rehearse(temp):
    run("docker", "run", "-d", "--privileged", "--name", NAME, "--hostname", "sanctuary", sanctuary.DIND, "--insecure-registry", "127.0.0.1:5000")
    check(until(lambda: "Server Version" in inside("docker info 2>/dev/null", may_fail=True)), "the pretend Sanctuary runs")
    inside("apk add -q --no-cache python3 curl grep openssl bash util-linux findutils coreutils diffutils sed && ln -sf /usr/local/bin/docker /usr/bin/docker && ln -sf /bin/grep /usr/bin/grep")
    inside("mkdir -p /etc/systemd/system && cat >/usr/bin/systemctl && chmod 755 /usr/bin/systemctl", stdin=SYSTEMCTL)

    run("docker", "exec", NAME, "mkdir", "-p", "/repo/scripts", "/repo/infra/ansible/roles")
    run("docker", "cp", str(REPO_ROOT / "scripts/test_production_megafoon.py"), f"{NAME}:/repo/scripts/")
    run("docker", "cp", str(REPO_ROOT / "infra/ansible/roles/production_megafoon"), f"{NAME}:/repo/infra/ansible/roles/")
    tests = inside("python3 -B /repo/scripts/test_production_megafoon.py 2>&1", may_fail=True)
    check("\nOK" in tests and "skipped" not in tests, "the tests of the program pass where there is a flock")

    root, custom = sanctuary.ROOT, sanctuary.CUSTOM
    inside(f"""mkdir -p {custom} {root}/letsencrypt/live/npm-1 && cd {root}/letsencrypt/live/npm-1 &&
      openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=example.test -addext 'subjectAltName=DNS:megafoon.example.test' -keyout privkey.pem -out fullchain.pem 2>/dev/null &&
      cat fullchain.pem >>/etc/ssl/certs/ca-certificates.crt""")
    inside(f"docker network create proxy_default; docker run -d --name nginx-proxy-manager --network proxy_default -e DISABLE_IPV6=true -p 80:80 -p 443:443 -v {root}/data:/data -v {root}/letsencrypt:/etc/letsencrypt {sanctuary.PROXY}")
    check(until(lambda: "successful" in inside("docker exec nginx-proxy-manager nginx -t 2>&1", may_fail=True)), "the real Nginx Proxy Manager runs")
    inside(f"docker run -d --name registry -p 127.0.0.1:5000:5000 {REGISTRY}")
    inside("mkdir -p /image && cat >/image/node", stdin=NODE)
    inside("cat >/image/Dockerfile", stdin=DOCKERFILE)
    inside("cd /image && docker build -q -t 127.0.0.1:5000/megafoon:test . && docker push -q 127.0.0.1:5000/megafoon:test")
    role = Role(temp, inside("docker inspect --format '{{index .RepoDigests 0}}' 127.0.0.1:5000/megafoon:test").strip())

    login = secrets.token_hex(32)
    inside(f"install -d -m 0700 {SECRETS}; umask 077; cat >{SECRETS}/oidc-client-secret", stdin=login)
    # A real one has sites already, and its own name for itself.
    inside("grep -q megafoon.example.test /etc/hosts || echo '127.0.0.1 megafoon.example.test' >>/etc/hosts")

    print("\nnothing filled in")
    role.deploy()
    check(all(has(name) == {} for name in ("web", "worker", "render")), "the deploy succeeds and no container has a setting for Instagram")
    check(environment("web")["OIDC_CLIENT_SECRET"] == login and "OIDC_CLIENT_SECRET" not in {**environment("worker"), **environment("render")}, "only web has the secret of the login")
    before = containers()
    check("result=unchanged" in role.deploy() and containers() == before, "a second time leaves every container alone")

    print("\nhalf filled in")
    values = made_up()
    put({name: values[name] for name in ("META_APP_ID", "ACCESS_KEY")})
    out = role.deploy(refused=True)
    check("only half filled in" in out and "meta-app-secret, meta-config-id" in out, "it is refused, and says which two are missing")
    check(containers() == before and "ACCESS_KEY" not in inside(f"cat {SECRETS}/instagram.env"), "and nothing was changed")

    print("\nin the wrong form")
    put({**values, "ACCESS_KEY": "kort"})
    out = role.deploy(refused=True)
    check("access-key (32 bytes as base64" in out and containers() == before, "it is refused, and says which one and what it should be")
    put(values)
    inside(f"chmod 644 {SECRETS}/meta-app-secret")
    check("meta-app-secret must be a file of root with mode 0600" in role.deploy(refused=True), "a file that others can read is refused")
    inside(f"chmod 600 {SECRETS}/meta-app-secret")

    print("\neverything filled in")
    check("result=restarted" in role.deploy(), "the deploy says that it is the same version with other settings")
    check(has("web") == has("worker") == values, "web and worker have the same four values")
    check(has("render") == {} and "OIDC_CLIENT_SECRET" not in {**environment("worker"), **environment("render")}, "render has none, and worker still has no secret of the login")
    now = containers()
    check(now["web"] != before["web"] and now["worker"] != before["worker"] and now["render"] == before["render"], "only web and worker were made again")
    cli = json.loads(inside("docker compose --project-name megafoon --project-directory /opt/tuinstra/megafoon --file /opt/tuinstra/megafoon/compose.yml --profile cli config --format json"))["services"]["cli"]
    check(not cli.get("environment"), "the commands by hand get no setting at all")
    check(inside(f"stat -c '%U %a' {SECRETS}/instagram.env").strip() == "root 600", "only root can read the file")
    check("result=unchanged" in role.deploy() and containers() == now, "a second time leaves every container alone")

    print("\none value changed")
    old, values = values, {**values, "META_APP_SECRET": secrets.token_hex(16)}
    put(values)
    check("result=restarted" in role.deploy() and has("web") == has("worker") == values, "the new value is in web and worker")
    now = containers()
    put({"ACCESS_KEY": made_up()["ACCESS_KEY"]})
    check("is another one than in the last deploy" in role.deploy(refused=True) and containers() == now, "another access-key is refused")
    inside(f"rm {' '.join(f'{SECRETS}/{file}' for file in NAMES.values())}")
    check("The access-key is gone" in role.deploy(refused=True) and containers() == now, "so is taking everything away")
    put(values)
    check("result=unchanged" in role.deploy() and has("worker") == values, "with the old one back all is well")

    print("\na container that stayed behind")
    inside(f"sed -i 's/^META_CONFIG_ID=.*/META_CONFIG_ID=99999/' {SECRETS}/instagram.env")
    check("web has other settings for Instagram than instagram.env" in role.deploy(refused=True, what=VERIFY), "verify sees it")
    check("result=restarted" not in role.deploy() and has("web") == values, "and a deploy puts the file right again")

    print("\nswitched off, as the playbook says")
    inside(f"rm {SECRETS}/instagram.env {' '.join(f'{SECRETS}/{file}' for file in NAMES.values())}")
    check("result=restarted" in role.deploy() and has("web") == has("worker") == {}, "no container has a setting for Instagram any more")

    logs = inside("for name in web worker render; do docker logs megafoon-$name-1 2>&1; done")
    hidden = [login, *(v for group in (old, values) for v in group.values())]
    check(not any(secret in role.shown + logs for secret in hidden), "no value is in what Ansible showed, also with -vvv and --diff, or in a log")


def main():
    for tool in ("docker", "ansible-playbook"):
        if not shutil.which(tool):
            raise SystemExit(f"needs {tool}")
    temp = Path(tempfile.mkdtemp(prefix="megafoon-role-"))
    try:
        rehearse(temp)
        print("\nthe role does what it promises")
    finally:
        if "--keep" not in sys.argv:
            subprocess.run(["docker", "rm", "-f", "-v", NAME], capture_output=True, check=False)
        shutil.rmtree(temp)


if __name__ == "__main__":
    main()
