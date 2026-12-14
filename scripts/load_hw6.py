"""Run k6 with a temporary read-only account on the local TLS gateway."""
import argparse
import os
import secrets
import subprocess
import sys
import uuid

from client import Client
from tls import CA, ROOT


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("replicas", type=int, choices=[2, 3], default=3, nargs="?")
    replicas = str(parser.parse_args().replicas)
    report = ROOT / "output" / "hw6" / f"load-{replicas}.json"
    account = {"username": "k6-" + uuid.uuid4().hex[:16], "role": "viewer",
               "password": secrets.token_urlsafe(24)}
    admin = Client(8086).login()
    created = None
    try:
        created = admin.json("/users", "POST", account)
        viewer = Client(8086).login(account["username"], account["password"])
        token = next(c.value for c in viewer.jar if c.name == "__Host-kopilka")
        command = ["docker", "run", "--rm", "-i", "--network", "kind", "-e", "K6_NO_USAGE_REPORT=true",
                   "-e", "REPLICAS=" + replicas, "-e", "TEST_SESSION",
                   "-v", str(CA / "ca.crt") + ":/ca.crt:ro", "-e", "SSL_CERT_FILE=/ca.crt",
                   "grafana/k6:1.3.0", "run", "--quiet", "-"]
        with (ROOT / "scripts" / "load_hw6.js").open("rb") as source:
            result = subprocess.run(command, cwd=ROOT, stdin=source, stdout=subprocess.PIPE,
                                    env={**os.environ, "TEST_SESSION": token})
        sys.stdout.buffer.write(result.stdout)
        if result.stdout:
            report.write_bytes(result.stdout)
        return result.returncode
    finally:
        if created:
            admin.json("/users/" + created["id"], "DELETE")
        admin.logout()


if __name__ == "__main__":
    sys.exit(main())
