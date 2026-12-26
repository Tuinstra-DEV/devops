#!/usr/bin/env python3
"""The role sanctuary_proxy_site on a pretend Sanctuary: Docker in Docker, with the real Nginx Proxy Manager.

Run by hand after a change to the role: it needs Docker, Ansible and about two minutes. It touches nothing outside
its own container, and takes that away at the end. Nothing here goes near the real Sanctuary.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

REPO_ROOT = Path(__file__).resolve().parents[1]
NAME = "sanctuary-proxy-test"
DIND = "docker:29-dind"
PROXY = "jc21/nginx-proxy-manager@sha256:d2af7b6fd844a03d20a4db93d0ec78391d66a87d71682ea84865bbb2493ad7de"
PYTHON = "python:3.14-alpine"
ROOT = "/mnt/nvme/docker/nginx-proxy-manager"
CUSTOM = f"{ROOT}/data/nginx/custom"

SERVICE = r'''
import http.server, json, time
class Service(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def answer(self):
        self.rfile.read(int(self.headers.get("content-length") or 0))
        status = 500 if self.path == "/broken" else 503 if self.path == "/own-503" else 200
        body = json.dumps({"ok": status == 200, "path": self.path}).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body if self.command != "HEAD" else b"")
    do_GET = do_HEAD = do_POST = answer
    def log_message(self, *_): pass
http.server.ThreadingHTTPServer(("", PORT), Service).serve_forever()
'''

PLAY = """
- hosts: all
  gather_facts: true
  tasks:
    - ansible.builtin.include_role: {name: sanctuary_proxy_site}
    - ansible.builtin.include_role: {name: sanctuary_proxy_site, tasks_from: verify}
      when: not ansible_check_mode
"""

SITES = {
    "megafoon": {"proxy_site_domain": "megafoon.example.test", "proxy_site_upstream": "megafoon:3000", "proxy_site_certificate": "npm-1", "proxy_site_check_path": "/healthz"},
    "authentik": {"proxy_site_domain": "login.example.test", "proxy_site_upstream": "authentik:9000", "proxy_site_certificate": "npm-1", "proxy_site_check_path": "/healthz", "proxy_site_tell_address": True},
}
PAGE = REPO_ROOT / "infra/ansible/roles/production_megafoon/files/megafoon-plat.html"


def run(*args, stdin=None, may_fail=False):
    done = subprocess.run(args, input=stdin, text=True, capture_output=True, check=False)
    if done.returncode and not may_fail:
        raise SystemExit(f"{' '.join(args)[:200]}\n{done.stdout}\n{done.stderr}")
    return done.stdout


def inside(command, **more):
    return run("docker", "exec", "-i", NAME, "sh", "-c", command, **more)


def check(good, words):
    print(("ok    " if good else "WRONG ") + words)
    if not good:
        raise SystemExit(1)


def role(site, temp, refused=False, **more):
    values = {"proxy_site_name": site, **SITES[site], **more}
    play = temp / "play.yml"
    play.write_text(PLAY, encoding="utf-8")
    done = subprocess.run(
        ["ansible-playbook", "--inventory", f"{NAME},", "--connection", "community.docker.docker", "--extra-vars", json.dumps(values), str(play)],
        env={**os.environ, "ANSIBLE_ROLES_PATH": str(REPO_ROOT / "infra/ansible/roles"), "ANSIBLE_HOST_KEY_CHECKING": "False", "ANSIBLE_LOCALHOST_WARNING": "False"},
        text=True, capture_output=True, check=False)
    if (done.returncode != 0) != refused:
        raise SystemExit(done.stdout[-6000:] + done.stderr[-2000:])
    return done.stdout


def ask(url, *options):
    """Status, headers and body of one answer, asked on Sanctuary itself."""
    domain = url.split("/")[2]
    quoted = " ".join(f"'{word}'" for word in options)
    text = inside(f"curl -sS --max-time 20 --resolve {domain}:443:127.0.0.1 -D /tmp/head -o /tmp/body -w '%{{http_code}} %{{time_total}}' {quoted} '{url}'; echo; cat /tmp/head; echo ------; cat /tmp/body", may_fail=True)
    head, body = text.split("------\n", 1)
    status, seconds = head.split("\n")[0].split()
    headers = {k.lower(): v.strip() for k, _, v in (line.partition(":") for line in head.split("\n")[2:]) if v}
    return int(status), headers, body, float(seconds)


def start_service(name, port):
    code = SERVICE.replace("PORT", str(port))
    inside(f"cat >/tmp/{name}.py", stdin=code)
    inside(f"docker rm -f {name} 2>/dev/null; docker run -d --name {name} --network {name}-edge -v /tmp/{name}.py:/service.py:ro {PYTHON} python /service.py")


def until(question, seconds=60):
    for _ in range(seconds):
        if question():
            return True
        time.sleep(1)
    return False


def rehearse(temp):
    run("docker", "run", "-d", "--privileged", "--name", NAME, "--hostname", "sanctuary", DIND)
    check(until(lambda: "Server Version" in inside("docker info 2>/dev/null", may_fail=True)), "the pretend Sanctuary runs")
    # Where they are on the real one.
    inside("apk add -q --no-cache python3 curl grep openssl && ln -sf /usr/local/bin/docker /usr/bin/docker && ln -sf /bin/grep /usr/bin/grep")
    inside(f"""mkdir -p {CUSTOM} {ROOT}/letsencrypt/live/npm-1 {ROOT}/data/nginx/proxy_host && cd {ROOT}/letsencrypt/live/npm-1 &&
      openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=example.test -addext 'subjectAltName=DNS:megafoon.example.test,DNS:login.example.test,DNS:other.example.test' -keyout privkey.pem -out fullchain.pem 2>/dev/null &&
      cp fullchain.pem /usr/local/share/ca-certificates/test.crt && update-ca-certificates >/dev/null 2>&1; cat fullchain.pem >>/etc/ssl/certs/ca-certificates.crt""")
    # A site made in the screens, to see that it notices nothing.
    inside(f"cat >{ROOT}/data/nginx/proxy_host/9.conf", stdin="""server {
  listen 443 ssl; server_name other.example.test;
  ssl_certificate /etc/letsencrypt/live/npm-1/fullchain.pem; ssl_certificate_key /etc/letsencrypt/live/npm-1/privkey.pem;
  location / { set $other http://nobody:80; proxy_pass $other; }
}
""")
    # In a network of its own, as Compose makes it. In the standard one it could not find a container by its name.
    inside(f"docker network create proxy_default; docker run -d --name nginx-proxy-manager --network proxy_default -e DISABLE_IPV6=true -p 80:80 -p 443:443 -v {ROOT}/data:/data -v {ROOT}/letsencrypt:/etc/letsencrypt {PROXY}")
    check(until(lambda: "successful" in inside("docker exec nginx-proxy-manager nginx -t 2>&1", may_fail=True) and "200" in inside("curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1/", may_fail=True)), "the real Nginx Proxy Manager runs")
    other_before = ask("https://other.example.test/", "-H", "Accept: text/html")

    for site, port in (("megafoon", 3000), ("authentik", 9000)):
        inside(f"docker network create {site}-edge")
        start_service(site, port)
        role(site, temp)
    conf = lambda site: inside(f"cat {CUSTOM}/tuinstra/{site}.conf")
    login_before, plain = conf("authentik"), conf("megafoon")
    check("@down" not in plain + login_before, "without a page the site is as it always was")

    page = {"proxy_site_down_page": str(PAGE)}
    check("Take the new site away" not in role("megafoon", temp, **page), "the role installs and verifies the site with its page")
    check("changed=0" in role("megafoon", temp, **page), "a second time changes nothing")
    role("authentik", temp)
    check(conf("authentik") == login_before, "the login is byte for byte what it was")

    site = "https://megafoon.example.test"
    html = ("-H", "Accept: text/html,application/xhtml+xml,*/*;q=0.8")
    check(ask(f"{site}/app", *html)[0] == 200, "with Megafoon there, its own page comes")
    for path, status in (("/broken", 500), ("/own-503", 503)):
        answer = ask(site + path, *html)
        check((answer[0], json.loads(answer[2])["path"]) == (status, path), f"its own {status} is left alone")

    def silent(words):
        for path in ("/", "/app/iets/planning?maand=2027-02", "/privacy", "/megafoon.html"):
            status, headers, body, _ = ask(site + path, *html)
            check((status, body) == (503, PAGE.read_text(encoding="utf-8")), f"{words}: {path} gives the page, with 503")
        check(headers["content-type"] == "text/html; charset=utf-8" and headers["cache-control"] == "no-store" and headers["x-robots-tag"] == "noindex"
              and headers["retry-after"] == "15" and "default-src 'none'" in headers["content-security-policy"], f"{words}: nobody keeps the page or lists it")
        for what, options in (("asking for data", ("-H", "Accept: application/json")), ("a picture", ("-H", "Accept: image/webp,*/*")),
                              ("nothing asked for", ("-H", "Accept:")), ("sending something", ("-X", "POST", "-d", "{}", *html)), ("changing something", ("-X", "PATCH", "-d", "{}"))):
            status, headers, body, _ = ask(f"{site}/api/plaatsen", *options)
            check((status, headers["content-type"], list(json.loads(body))) == (503, "application/json", ["message"]), f"{words}: {what} gets no page")
        status, headers, body, _ = ask(f"{site}/app", "-I", *html)
        check(status == 503 and "text/html" in headers["content-type"], f"{words}: only the head works too")

    inside("docker stop -t 1 megafoon")
    silent("stopped")
    check(ask("https://login.example.test/healthz")[0] == 200, "the login still works")
    other = ask("https://other.example.test/", *html)
    check((other[0], other[2]) == (other_before[0], other_before[2]) and "stil" not in other[2], "a site from the screens shows what it always showed")

    # There, but nothing listens.
    inside(f"docker rm -f megafoon; docker run -d --name megafoon --network megafoon-edge {PYTHON} sleep 600")
    silent("not listening")
    # The address answers nothing at all, as with a computer that hangs.
    inside("nsenter -t $(docker inspect -f '{{.State.Pid}}' megafoon) -n iptables -A INPUT -p tcp --dport 3000 -j DROP")
    status, _, _, seconds = ask(f"{site}/app", *html)
    check(status == 503 and seconds < 8, f"hanging: the page is there after {seconds:.1f} seconds")

    start_service("megafoon", 3000)
    check(until(lambda: ask(f"{site}/healthz")[0] == 200, 40), "back: Megafoon answers again without touching the proxy")

    inside("docker stop -t 1 megafoon; docker restart -t 5 nginx-proxy-manager")
    check(until(lambda: ask(f"{site}/app", *html)[0] == 503), "the proxy also starts while Megafoon is away, and shows the page")
    inside("docker start megafoon")
    until(lambda: ask(f"{site}/healthz")[0] == 200)

    good = conf("megafoon")
    out = role("megafoon", temp, refused=True, **page, proxy_site_max_body="nonsense")
    check("The proxy is fine without the change" in out and conf("megafoon") == good, "a wrong setting is refused and the site is put back")
    check(ask(f"{site}/healthz")[0] == 200, "and it still answers")
    inside(f"echo x >>{CUSTOM}/tuinstra/megafoon.html")
    changed = role("megafoon", temp, **page)
    check("changed=" in changed and inside(f"cat {CUSTOM}/tuinstra/megafoon.html") == PAGE.read_text(encoding="utf-8"), "a page that was changed on the server is put right")
    logs = inside(f"cat {ROOT}/data/logs/*.log 2>/dev/null; docker logs nginx-proxy-manager 2>&1", may_fail=True)
    check("megafoon.example.test" not in logs and "/app/iets" not in logs, "no visitor of Megafoon is in any log")


def main():
    for tool in ("docker", "ansible-playbook"):
        if not shutil.which(tool):
            raise SystemExit(f"needs {tool}")
    temp = Path(tempfile.mkdtemp(prefix="sanctuary-proxy-"))
    try:
        rehearse(temp)
        print("\nthe proxy does what it promises")
    finally:
        if "--keep" not in sys.argv:
            subprocess.run(["docker", "rm", "-f", "-v", NAME], capture_output=True, check=False)
        shutil.rmtree(temp)


if __name__ == "__main__":
    main()
