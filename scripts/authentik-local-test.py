#!/usr/bin/env python3
"""Prove the authentik setup in infra/authentik on this computer.

Starts a separate, empty installation with random secrets, checks it from the
outside like a browser and like Megafoon would, and removes it again.
Needs Docker with Compose. Never point this at a real installation.

    python3 scripts/authentik-local-test.py [--keep]
"""
import base64
import hashlib
import json
import os
import platform
import queue
import re
import secrets
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "infra" / "authentik"
PROJECT = "authentik-selftest"
PORT = os.environ.get("AUTHENTIK_TEST_PORT", "9010")
BASE = f"http://localhost:{PORT}"
MEGAFOON = "http://megafoon.test"
CALLBACK = f"{MEGAFOON}/api/auth/callback"
CLIENT_SECRET = secrets.token_hex(32)
logouts: "queue.Queue[tuple[str, dict]]" = queue.Queue()


class LogoutReceiver(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        token = urllib.parse.parse_qs(body).get("logout_token", [""])[0]
        self.send_response(200)
        self.end_headers()
        logouts.put((self.path, claims(token)[1]))

    def log_message(self, *_):
        pass


# A software passkey. It runs in the worker, which has the needed libraries.
PASSKEY = """
import base64, hashlib, json, os, struct, sys
import cbor2
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
b64 = lambda raw: base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
ask = json.load(sys.stdin)
client = json.dumps({"type": ask["type"], "challenge": ask["challenge"],
                     "origin": ask["origin"], "crossOrigin": False}).encode()
flags = 0x01 | (0x04 if ask["verified"] else 0)
rp = hashlib.sha256(b"localhost").digest()
if ask["type"] == "webauthn.create":
    key, credential = ec.generate_private_key(ec.SECP256R1()), os.urandom(32)
    point = key.public_key().public_numbers()
    cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: point.x.to_bytes(32), -3: point.y.to_bytes(32)})
    data = rp + struct.pack(">BI", flags | 0x40, 0) + bytes(16)
    data += struct.pack(">H", 32) + credential + cose
    response = {"attestationObject": b64(cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data}))}
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
else:
    pem, credential = ask["key"], base64.urlsafe_b64decode(ask["id"] + "=")
    key = serialization.load_pem_private_key(pem.encode(), None)
    data = rp + struct.pack(">BI", flags, 0)
    signature = key.sign(data + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
    response = {"authenticatorData": b64(data), "signature": b64(signature), "userHandle": None}
response["clientDataJSON"] = b64(client)
print(json.dumps({"key": pem, "credential": {"id": b64(credential), "rawId": b64(credential),
      "type": "public-key", "clientExtensionResults": {}, "response": response}}))
"""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


class Browser:
    """Small cookie-keeping client; never follows redirects by itself."""

    def __init__(self):
        self.cookies: dict[str, str] = {}
        self.opener = urllib.request.build_opener(NoRedirect)

    def request(self, url, data=None, headers=None):
        request = urllib.request.Request(urllib.parse.urljoin(BASE, url), data=data)
        for name, value in (headers or {}).items():
            request.add_header(name, value)
        if self.cookies:
            request.add_header("Cookie", "; ".join(f"{k}={v}" for k, v in self.cookies.items()))
        try:
            response = self.opener.open(request, timeout=30)
        except urllib.error.HTTPError as error:
            response = error
        for cookie in response.headers.get_all("Set-Cookie") or []:
            name, value = cookie.split(";", 1)[0].split("=", 1)
            self.cookies[name] = value
        return response.status, response.headers.get("Location"), response.read().decode()

    def request_raw(self, url):
        """The status of a file that is not text."""
        try:
            with self.opener.open(urllib.parse.urljoin(BASE, url), timeout=30) as response:
                return response.status if response.read() else 0
        except urllib.error.HTTPError as error:
            return error.code

    def flow(self, slug, query=""):
        url = f"/api/v3/flows/executor/{slug}/?query={urllib.parse.quote(query)}"
        for _ in range(10):
            status, location, body = self.request(url, headers={"Accept": "application/json"})
            if status in (301, 302):
                url = location
                continue
            return json.loads(body)
        raise AssertionError(f"flow {slug} keeps redirecting")


def claims(token):
    header, payload = (
        json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        for part in token.split(".")[:2]
    )
    return header, payload


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print(f"ok   {message}")


def compose(*args, env=None, capture=False, stdin=None):
    command = ["docker", "compose", "--project-name", PROJECT, "--env-file", os.devnull]
    command += ["-f", str(ROOT / "compose.yml"), "-f", str(ROOT / "compose.local.yml"), *args]
    result = subprocess.run(command, env=env, text=True, encoding="utf-8", input=stdin,
                            stdout=subprocess.PIPE if capture else None,
                            stderr=subprocess.PIPE if capture else None)
    if result.returncode:
        print((result.stdout or "")[-3000:], (result.stderr or "")[-3000:], file=sys.stderr)
        raise SystemExit(f"docker compose {args[0]} failed")
    return result.stdout


def shell(env, code):
    """Run code in authentik and return the JSON it prints after a marker."""
    out = compose("exec", "-T", "worker", "ak", "shell", "-c",
                  "import json\n" + code, env=env, capture=True)
    found = re.search(r"^RESULT (.*)$", out, re.M)
    return json.loads(found.group(1)) if found else None


def login_link(env, username):
    """The way in for a new account or lost passkeys, see the runbook."""
    out = compose("exec", "-T", "worker", "ak", "create_recovery_key", "5", username,
                  env=env, capture=True)
    return re.search(r"^/recovery/use-token/\S+$", out, re.M).group(0)


def signed_in(env, username):
    browser = Browser()
    status, location, _ = browser.request(login_link(env, username))
    if status != 302 or "authentik_session" not in browser.cookies:
        raise AssertionError(f"login link for {username} failed: {status} {location}")
    return browser


def answer_flow(browser, slug, answer):
    """Submit one answer to a login or setup flow and return what comes next."""
    url = f"/api/v3/flows/executor/{slug}/?query="
    headers = {"Accept": "application/json", "Content-Type": "application/json",
               "X-authentik-CSRF": browser.cookies.get("authentik_csrf", "")}
    status, location, body = browser.request(url, json.dumps(answer).encode(), headers)
    return browser.flow(slug) if status in (301, 302) else json.loads(body)


def passkey(env, kind, challenge, verified=True, key=None):
    ask = {"type": f"webauthn.{kind}", "challenge": challenge, "origin": BASE, "verified": verified}
    if key:
        ask |= {"key": key["key"], "id": key["credential"]["id"]}
    return json.loads(compose("exec", "-T", "worker", "python", "-c", PASSKEY,
                              env=env, capture=True, stdin=json.dumps(ask)))


def passkey_login(env, key, verified=True):
    browser = Browser()
    asked = browser.flow("passkey-login")["device_challenges"][0]["challenge"]["challenge"]
    signed = passkey(env, "get", asked, verified, key)
    return browser, answer_flow(browser, "passkey-login", {
        "component": "ak-stage-authenticator-validate", "webauthn": signed["credential"]})


def way_in(browser):
    """The address of the login page that somebody gets who opens Megafoon."""
    query = urllib.parse.urlencode({
        "response_type": "code", "client_id": "megafoon", "redirect_uri": CALLBACK,
        "scope": "openid", "state": "state", "code_challenge_method": "S256",
        "code_challenge": base64.urlsafe_b64encode(bytes(32)).rstrip(b"=").decode(),
    })
    location = f"/application/o/authorize/?{query}"
    for _ in range(5):
        status, following, _ = browser.request(location)
        if status not in (301, 302):
            break
        location = following
    return location


def authorize(browser, redirect_uri=CALLBACK):
    """Open Megafoon's login as this browser. Returns (code, verifier, last answer)."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    query = urllib.parse.urlencode({
        "response_type": "code", "client_id": "megafoon", "redirect_uri": redirect_uri,
        "scope": "openid profile offline_access", "state": "state", "nonce": "nonce",
        "code_challenge": challenge.decode(), "code_challenge_method": "S256",
    })
    status, location, body = browser.request(f"/application/o/authorize/?{query}")
    for _ in range(5):
        if status != 302:
            return None, verifier, body
        if location.startswith(MEGAFOON):
            break
        flow = re.match(r"(?:https?://[^/]+)?/if/flow/([^/]+)/\??(.*)", location)
        if not flow:
            status, location, body = browser.request(location)
            continue
        answer = browser.flow(flow.group(1), flow.group(2))
        if answer.get("component") != "xak-flow-redirect":
            return None, verifier, json.dumps(answer)
        status, location = 302, answer["to"]
    code = urllib.parse.parse_qs(urllib.parse.urlparse(location).query).get("code", [None])[0]
    return code, verifier, location


def exchange(code, verifier, secret=CLIENT_SECRET):
    data = urllib.parse.urlencode({
        "grant_type": "authorization_code", "code": code, "redirect_uri": CALLBACK,
        "client_id": "megafoon", "client_secret": secret, "code_verifier": verifier,
    }).encode()
    status, _, body = Browser().request("/application/o/token/", data=data)
    return status, json.loads(body)


def refresh(token):
    data = urllib.parse.urlencode({
        "grant_type": "refresh_token", "refresh_token": token,
        "client_id": "megafoon", "client_secret": CLIENT_SECRET,
    }).encode()
    status, _, body = Browser().request("/application/o/token/", data=data)
    return status, json.loads(body)


def run(env):
    # Containers
    ids = compose("ps", "-q", env=env, capture=True).split()
    for item in json.loads(subprocess.run(["docker", "inspect", *ids], check=True, text=True,
                                          stdout=subprocess.PIPE).stdout):
        name = item["Config"]["Labels"]["com.docker.compose.service"]
        mounts = [m.get("Source", "") + m["Destination"] for m in item["Mounts"]]
        check(not any("docker.sock" in m for m in mounts), f"{name}: no Docker socket")
        check(item["Config"]["User"] not in ("", "0", "root"), f"{name}: does not run as root")
        check(item["HostConfig"]["Memory"] > 0, f"{name}: has a memory limit")

    # Settings from files
    verify = (ROOT / "verify.py").read_text(encoding="utf-8")
    out = compose("exec", "-T", "worker", "ak", "shell", "-c", verify, env=env, capture=True)
    check("VERIFY OK" in out, "verify.py accepts the installation")
    shell(env, """
from authentik.blueprints.models import BlueprintInstance
BlueprintInstance.objects.filter(path__startswith="tuinstra/").update(last_applied_hash="")
""")
    out = compose("exec", "-T", "worker", "ak", "shell", "-c", verify, env=env, capture=True)
    check("VERIFY OK" in out, "the settings can be applied again, as happens on an update")
    result = shell(env, """
from authentik.admin.models import SystemSettings
print("RESULT", json.dumps(SystemSettings.objects.get().avatars))
SystemSettings.objects.update(event_retention="days=366")
""")
    check(result == "initials", "no pictures from Gravatar")
    out = compose("exec", "-T", "worker", "ak", "shell", "-c",
                  verify.replace("sys.exit(1)", "sys.exit(0)"), env=env, capture=True)
    check("VERIFY FAILED: events" in out, "verify.py refuses to keep events for more than a year")
    shell(env, """
from authentik.admin.models import SystemSettings
SystemSettings.objects.update(event_retention="days=365")
""")
    result = shell(env, """
from authentik.core.models import User, Group
member = User.objects.create(username="member", name="Member", email="member@example.test")
User.objects.create(username="outsider", name="Outsider", email="outsider@example.test")
Group.objects.get(name="megafoon").users.add(member)
print("RESULT " + json.dumps({"uuid": str(member.uuid)}))
""")

    # Ways in
    answer = Browser().flow("passkey-login")
    check(answer["component"] == "ak-stage-authenticator-validate"
          and [c["device_class"] for c in answer["device_challenges"]] == ["webauthn"]
          and answer["device_challenges"][0]["challenge"]["userVerification"] == "required",
          "login asks for a passkey with user verification, and nothing else")
    for slug in ("default-authentication-flow", "default-password-change", "initial-setup",
                 "default-source-enrollment"):
        check(Browser().flow(slug)["component"] == "ak-stage-access-denied", f"closed: {slug}")
    check("passkey-login" in str(Browser().request("/flows/-/default/authentication/")[1]),
          "the default login is the passkey login")

    # The look: Tuinstra.DEV everywhere, and Megafoon on its own way in
    style = (ROOT / "blueprints" / "login.css").read_text(encoding="utf-8")
    for address in sorted(set(re.findall(r'url\("(/[^"]+)"\)', style))):
        check(Browser().request_raw(address) == 200, f"served: {address.rsplit('/', 1)[1]}")
    status, _, page = Browser().request("/if/flow/passkey-login/")
    check(status == 200 and 'lang="nl"' in page and "Tuinstra.DEV" in page and "--login-name" in page,
          "the login page is in Dutch and has the look of Tuinstra.DEV")
    own = Browser().flow("megafoon-login")
    check(own["flow_info"]["title"] == "Inloggen bij Megafoon" and own["component"] == answer["component"]
          and own["device_challenges"][0]["challenge"]["userVerification"] == "required",
          "Megafoon has its own login page, which asks the same")
    check("/if/flow/megafoon-login/" in way_in(Browser()), "who opens Megafoon gets that page")
    shell(env, """
from authentik.brands.models import Brand
Brand.objects.filter(default=True).update(branding_custom_css="old")
""")
    out = compose("exec", "-T", "worker", "ak", "shell", "-c", verify, env=env, capture=True)
    check("VERIFY OK" in out and "--login-name" in Browser().request("/if/flow/passkey-login/")[2],
          "verify.py brings in a changed style sheet")

    # A new account: one login link, then a passkey
    member = Browser()
    link = login_link(env, "member")
    member.request(link)
    check(Browser().request(link)[0] == 404, "a login link works only once")
    setup = "default-authenticator-webauthn-setup"
    asked = member.flow(setup)["registration"]
    check(asked["authenticatorSelection"]["residentKey"] == "required"
          and asked["authenticatorSelection"]["userVerification"] == "required",
          "a new passkey must work without a username and ask for verification")
    key = passkey(env, "create", asked["challenge"])
    done = answer_flow(member, setup, {"component": "ak-stage-authenticator-webauthn",
                                       "response": key["credential"]})
    check(done["component"] == "xak-flow-redirect", "a passkey can be registered")
    _, refused = passkey_login(env, key, verified=False)
    check("response_errors" in refused, "a passkey without fingerprint, face or PIN is refused")
    member, done = passkey_login(env, key)
    check(done["component"] == "xak-flow-redirect", "logging in with the passkey works")

    # Megafoon: member
    code, verifier, last = authorize(member)
    check(code, "member of the group gets into Megafoon")
    check(exchange(code, "x" * 64)[0] == 400, "a wrong PKCE verifier is refused")
    code, verifier, _ = authorize(member)
    check(exchange(code, verifier, "wrong")[0] in (400, 401), "a wrong client secret is refused")
    code, verifier, _ = authorize(member)
    status, tokens = exchange(code, verifier)
    check(status == 200, "Megafoon can exchange the code")
    check(exchange(code, verifier)[0] == 400, "a code works only once")
    header, token = claims(tokens["id_token"])
    check(header["alg"] == "RS256", "the ID token is signed with RS256")
    check(token["iss"] == f"{BASE}/application/o/megafoon/" and token["aud"] == "megafoon"
          and token["nonce"] == "nonce", "issuer, audience and nonce are right")
    check(token["sub"] == result["uuid"], "sub is the fixed account number")
    check("megafoon" in token["groups"] and "email" not in token,
          "the ID token has groups and no e-mail address")
    code, _, last = authorize(member, "https://evil.test/callback")
    check(code is None and "evil.test/callback?" not in last, "another return address is refused")

    # Megafoon: everybody else
    code, _, _ = authorize(Browser())
    check(code is None, "a visitor without a login stays out")
    for username in ("outsider", "akadmin"):
        code, _, last = authorize(signed_in(env, username))
        check(code is None and "denied" in last.lower(), f"{username}, outside the group, stays out")

    # Leaving the group: visible when Megafoon refreshes, and no new login
    status, tokens = refresh(tokens["refresh_token"])
    check(status == 200 and "megafoon" in claims(tokens["id_token"])[1]["groups"],
          "refreshing returns the current groups")
    membership = """
from authentik.core.models import User, Group
Group.objects.get(name="megafoon").users.%s(User.objects.get(username="member"))
"""
    shell(env, membership % "remove")
    status, tokens = refresh(tokens["refresh_token"])
    check(status == 200 and "megafoon" not in claims(tokens["id_token"])[1].get("groups", []),
          "after leaving the group, refreshing shows it")
    check(authorize(member)[0] is None, "after leaving the group, Megafoon stays closed")
    shell(env, membership % "add")

    # Logging out and blocking reach Megafoon
    check(logouts.empty(), "no logout was sent before logging out")
    hint = tokens["id_token"]
    query = {"id_token_hint": hint, "post_logout_redirect_uri": "https://evil.test/"}
    status, _, _ = member.request("/application/o/megafoon/end-session/?" + urllib.parse.urlencode(query))
    check(status == 400, "another return address after logging out is refused")
    query["post_logout_redirect_uri"] = f"{MEGAFOON}/login"
    member.request("/application/o/megafoon/end-session/?" + urllib.parse.urlencode(query))
    done = member.flow("default-invalidation-flow")
    check(done.get("to") == f"{MEGAFOON}/login", "logging out returns to Megafoon's login page")
    path, logout = logouts.get(timeout=60)
    check(path == "/api/auth/backchannel-logout" and logout["sub"] == token["sub"]
          and logout["sid"] == token["sid"], "logging out is reported to Megafoon with sub and sid")
    check(authorize(member)[0] is None, "after logging out, the next login needs the passkey again")

    member = signed_in(env, "member")
    code, verifier, _ = authorize(member)
    _, tokens = exchange(code, verifier)
    sid = claims(tokens["id_token"])[1]["sid"]
    shell(env, """
from authentik.core.models import User
user = User.objects.get(username="member"); user.is_active = False; user.save()
""")
    check(logouts.get(timeout=60)[1]["sid"] == sid, "blocking an account is reported to Megafoon")
    check(authorize(member)[0] is None, "a blocked account stays out")
    check(refresh(tokens["refresh_token"])[0] == 400, "a blocked account cannot refresh")


def main():
    host = "0.0.0.0" if platform.system() == "Linux" else "127.0.0.1"
    receiver = HTTPServer((host, 0), LogoutReceiver)
    threading.Thread(target=receiver.serve_forever, daemon=True).start()
    env = {
        **os.environ,
        "AUTHENTIK_URL": BASE,
        "AUTHENTIK_LOCAL_PORT": PORT,
        "AUTHENTIK_EDGE_NETWORK": "unused",
        "AUTHENTIK_TRUSTED_PROXY_CIDRS": "127.0.0.0/8",
        "AUTHENTIK_SECRET_KEY": secrets.token_hex(32),
        "AUTHENTIK_DB_PASSWORD": secrets.token_hex(32),
        "AUTHENTIK_BOOTSTRAP_PASSWORD": secrets.token_hex(32),
        "MEGAFOON_URL": MEGAFOON,
        "MEGAFOON_BACKCHANNEL_URL": f"http://host.docker.internal:{receiver.server_port}",
        "MEGAFOON_OIDC_CLIENT_SECRET": CLIENT_SECRET,
    }
    compose("down", "--volumes", env=env, capture=True)
    try:
        compose("up", "--detach", "--wait", "--wait-timeout", "300", env=env)
        run(env)
        print("authentik local test passed")
    finally:
        if "--keep" not in sys.argv:
            compose("down", "--volumes", env=env, capture=True)


if __name__ == "__main__":
    main()
