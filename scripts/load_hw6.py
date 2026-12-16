"""Exercise the API tier behind a private copy of the gateway's HAProxy."""
import argparse
from contextlib import contextmanager
import json
import re
import secrets
import subprocess
import sys
import time
import uuid

from client import Client
from start_hw6 import KUBE, ROOT, read, run


def wait_for_pool(pod, replicas):
    # /health/gateway only requires one server. Warm up all expected backends
    # before k6 starts, keeping these requests out of the measured sample.
    expected = {f"operations-{i}" for i in range(replicas)}
    probe = ("for i in 1 2 3 4 5 6; do "
             "wget -S -T 2 -O /dev/null http://127.0.0.1:8081/health/ready 2>&1; done")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        result = subprocess.run([*KUBE, "exec", pod, "-c", "haproxy", "--", "sh", "-ec", probe],
                                cwd=ROOT, text=True, stdout=subprocess.PIPE, timeout=18)
        seen = re.findall(r"^\s*X-Backend:\s*(operations-\d+)\s*$", result.stdout, re.I | re.M)
        if result.returncode == 0 and len(seen) == 6 and set(seen) == expected:
            return
        time.sleep(2)
    raise RuntimeError(f"Load-test HAProxy did not reach exactly {replicas} pods")


@contextmanager
def load_pod(replicas):
    # Reuse the live image and Kustomize-generated ConfigMap name, without
    # copying the gateway labels, TLS volume, public listener or Service.
    gateway = json.loads(read(*KUBE, "get", "deployment/gateway", "-o", "json"))
    spec = gateway["spec"]["template"]["spec"]
    proxy = next(c for c in spec["containers"] if c["name"] == "haproxy")
    config = next(v for v in spec["volumes"] if v["name"] == "proxy-config")
    name = "hw6-load-" + uuid.uuid4().hex[:16]
    pod = "pod/" + name
    runner = {
        "name": "k6", "image": "grafana/k6:1.3.0", "imagePullPolicy": "IfNotPresent",
        "command": ["sleep", "300"],
        "env": [{"name": "K6_NO_USAGE_REPORT", "value": "true"},
                {"name": "REPLICAS", "value": str(replicas)}],
        "securityContext": {"allowPrivilegeEscalation": False, "runAsNonRoot": True,
                            "capabilities": {"drop": ["ALL"]}},
        "resources": {"requests": {"cpu": "100m", "memory": "64Mi"},
                      "limits": {"cpu": "1", "memory": "256Mi"}},
    }
    manifest = {
        "apiVersion": "v1", "kind": "Pod", "metadata": {"name": name},
        "spec": {"automountServiceAccountToken": False, "restartPolicy": "Never",
                 "activeDeadlineSeconds": 300, "terminationGracePeriodSeconds": 2,
                 "volumes": [config], "containers": [proxy, runner]},
    }
    run(*KUBE, "create", "-f", "-", input=json.dumps(manifest).encode(), stdout=sys.stderr)
    try:
        run(*KUBE, "wait", pod, "--for=condition=Ready", "--timeout=150s", stdout=sys.stderr)
        wait_for_pool(pod, replicas)
        yield pod
    finally:
        run(*KUBE, "delete", pod, "--ignore-not-found", "--timeout=30s", stdout=sys.stderr)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("replicas", type=int, choices=[2, 3], default=3, nargs="?")
    replicas = parser.parse_args().replicas
    report = ROOT / "output" / "hw6" / f"load-{replicas}.json"
    source = (ROOT / "scripts" / "load_hw6.js").read_bytes()
    account = {"username": "k6-" + uuid.uuid4().hex[:16], "role": "viewer",
               "password": secrets.token_urlsafe(24)}
    admin = Client(8086).login()
    created = None
    try:
        created = admin.json("/users", "POST", account)
        viewer = Client(8086).login(account["username"], account["password"])
        token = next(c.value for c in viewer.jar if c.name == "__Host-kopilka")
        with load_pod(replicas) as pod:
            # The first line is consumed by the shell, the remainder by k6.
            # Neither the Pod spec nor the kubectl command contains the cookie.
            command = [*KUBE, "exec", "-i", pod, "-c", "k6", "--", "sh", "-ec",
                       "IFS= read -r TEST_SESSION; export TEST_SESSION; exec k6 run --quiet -"]
            result = subprocess.run(command, cwd=ROOT, input=token.encode() + b"\n" + source,
                                    stdout=subprocess.PIPE, timeout=100)
        if result.stdout:
            json.loads(result.stdout)
            report.write_bytes(result.stdout)
            sys.stdout.buffer.write(result.stdout)
        elif not result.returncode:
            raise RuntimeError("Missing k6 report")
        return result.returncode
    finally:
        try:
            if created:
                admin.json("/users/" + created["id"], "DELETE")
        finally:
            admin.logout()


if __name__ == "__main__":
    sys.exit(main())
