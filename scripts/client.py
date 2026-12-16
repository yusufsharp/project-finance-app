"""Authenticated local HTTPS checks. No global trust-store changes."""
from http.cookiejar import CookieJar
import json
import os
import secrets
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request

from tls import CA, OUT, ROOT

PASSWORD = OUT / "admin.password"


def ensure_admin(reset=False):
    # Only the explicit local recovery command may replace an existing password.
    if not PASSWORD.exists() or reset:
        password = secrets.token_urlsafe(24)
    else:
        password = PASSWORD.read_text().strip()
    code = """import sys
import hmac
from access import bootstrap, password_hash
from server import database
password = sys.stdin.read().strip()
with database() as conn:
    bootstrap(conn, password)
    account = conn.execute("SELECT id, password_hash FROM app_users WHERE username='admin' FOR UPDATE").fetchone()
    stored = account["password_hash"]
    if sys.argv[1] == "reset":
        conn.execute("UPDATE app_users SET password_hash=%s WHERE id=%s", (password_hash(password), account["id"]))
        conn.execute("DELETE FROM app_sessions WHERE user_id=%s", (account["id"],))
    elif not hmac.compare_digest(stored, password_hash(password, stored.split("$")[2])):
        sys.exit("Local admin password missing or outdated. See docs/HW7.md for reset-admin recovery.")
"""
    subprocess.run(["docker", "compose", "exec", "-T", "--user", "nobody", "operations",
                    "python", "-c", code, "reset" if reset else "init"],
                   input=password.encode(), cwd=ROOT, check=True)
    if not PASSWORD.exists() or reset:
        staged = PASSWORD.with_suffix("." + secrets.token_hex(8))
        with os.fdopen(os.open(staged, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
            stream.write(password + "\n")
        staged.replace(PASSWORD)
    PASSWORD.chmod(0o600)


def context():
    ctx = ssl.create_default_context(cafile=str(CA / "trusted.pem"))
    ctx.verify_flags |= ssl.VERIFY_CRL_CHECK_LEAF
    return ctx


class Client:
    def __init__(self, port=8080, *, wait_for_quota=True):
        self.base = f"https://127.0.0.1:{port}"
        self.wait_for_quota = wait_for_quota
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context()),
            urllib.request.HTTPCookieProcessor(self.jar))

    def open(self, path, method="GET", payload=None, headers=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(self.base + path, method=method, data=data,
                                     headers={"Content-Type": "application/json", "X-Kopilka": "1",
                                              **(headers or {})})
        # A WAF refusal happens before proxy_pass. Never retry a write on
        # a network error, an API failure or an unrecognised 429 response.
        deadline = time.monotonic() + 75
        while True:
            try:
                return self.opener.open(req, timeout=20)
            except urllib.error.HTTPError as error:
                retry = error.headers.get("Retry-After", "")
                if (not self.wait_for_quota or error.code != 429
                        or error.headers.get("X-WAF-Rule") != "ip-window"
                        or not retry.isdecimal() or not 1 <= int(retry) <= 60
                        or time.monotonic() + int(retry) > deadline):
                    raise
                error.close()
                print(f"WAF: waiting {retry}s for the next slot", flush=True, file=sys.stderr)
                time.sleep(int(retry))

    def json(self, *args, **kwargs):
        with self.open(*args, **kwargs) as response:
            return json.load(response)

    def login(self, username="admin", password=None):
        if password is None:
            password = PASSWORD.read_text().strip()
        self.json("/auth/login", "POST", {"username": username, "password": password})
        return self

    def logout(self):
        self.json("/auth/logout", "POST")


def manual_session():
    """Create a private cookie file for local curl commands, or revoke it."""
    import argparse
    from http.cookiejar import MozillaCookieJar
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["login", "logout", "reset-admin"])
    args = parser.parse_args()
    file = OUT / "curl.cookies"
    if args.command == "reset-admin":
        ensure_admin(reset=True)
        file.unlink(missing_ok=True)
        print("New administrator password saved in output/hw7/admin.password")
        return
    jar = MozillaCookieJar(str(file))
    client = Client()
    if file.exists():
        jar.load(ignore_discard=True)
        for morsel in jar:
            client.jar.set_cookie(morsel)
        client.logout()
        file.unlink()
    if args.command == "login":
        client.login()
        jar.clear()
        for morsel in client.jar:
            jar.set_cookie(morsel)
        jar.save(ignore_discard=True)
        file.chmod(0o600)
        print("Admin session saved locally in output/hw7/curl.cookies")


if __name__ == "__main__":
    manual_session()
