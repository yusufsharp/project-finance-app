#!/usr/bin/env python3
"""Run the HTTPS tier on a dedicated local kind node beside the Compose stack."""
import base64
import ipaddress
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.request

import tls
from client import ensure_admin, context

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output" / "hw6"
KIND = shutil.which("kind") or str(OUT / "kind")
CLUSTER = "finance-hw6"
NODE = CLUSTER + "-control-plane"
CONFIG = str(OUT / "kubeconfig")
KUBE = ["kubectl", "--kubeconfig", CONFIG, "--context", "kind-" + CLUSTER, "-n", "finance"]


def run(*args, **kwargs):
    subprocess.run(args, cwd=ROOT, check=True, **kwargs)


def read(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def connect_networks():
    # Use the actual Compose project name, including any -p/COMPOSE_PROJECT_NAME override.
    cid = read("docker", "compose", "ps", "-q", "operations")
    project = read("docker", "inspect", "-f", '{{index .Config.Labels "com.docker.compose.project"}}', cid)
    attached = json.loads(read("docker", "inspect", "-f", "{{json .NetworkSettings.Networks}}", NODE))
    for segment in ("data", "messaging"):
        network = project + "_" + segment
        if network not in attached:
            run("docker", "network", "connect", network, NODE)


def load_images():
    images = ["haproxy:3.2-alpine"]
    for service in ("operations", "frontend"):
        cid = read("docker", "compose", "ps", "-q", service)
        image = read("docker", "inspect", "-f", "{{.Image}}", cid)
        name = f"finance-{service}:hw6"
        run("docker", "tag", image, name)
        images.append(name)
    # Docker Desktop can retain a multi-platform index with only the native layers.
    # Import just that platform, without asking kind to unpack every architecture.
    platform = read("docker", "image", "inspect", "-f", "{{.Os}}/{{.Architecture}}", images[1])
    with subprocess.Popen(["docker", "image", "save", "--platform", platform, *images],
                          cwd=ROOT, stdout=subprocess.PIPE) as archive:
        run("docker", "exec", "-i", NODE, "ctr", "-n", "k8s.io", "images", "import",
            "--platform", platform, "-", stdin=archive.stdout)
        if archive.wait() != 0:
            sys.exit("Docker image export failed")


def gateway_tls():
    # Only the public-facing server key enters the gateway. The CA key stays on the host.
    secret = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "ingress-tls"},
              "type": "kubernetes.io/tls", "data": {
                  key: base64.b64encode((tls.TLS / key).read_bytes()).decode()
                  for key in ("tls.crt", "tls.key")}}
    run(*KUBE, "apply", "--server-side", "-f", "-", input=json.dumps(secret).encode())


def gateway_acl():
    networks = json.loads(read("docker", "network", "inspect", "kind", "-f", "{{json .IPAM.Config}}"))
    subnet = next(ipaddress.ip_network(n["Subnet"]) for n in networks if ":" not in n["Subnet"])
    if not subnet.is_private:
        sys.exit("Expected a private kind network.")
    acl = {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "ingress-acl"},
           "data": {"client-cidr": str(subnet)}}
    run(*KUBE, "apply", "--server-side", "-f", "-", input=json.dumps(acl).encode())


def deploy():
    # Send the one shared password via stdin, without copying .env or writing a Secret to disk.
    password = read("docker", "compose", "exec", "-T", "operations", "printenv", "POSTGRES_PASSWORD")
    if not password:
        sys.exit("Empty database password")
    secret = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "credentials"},
              "data": {"password": base64.b64encode(password.encode()).decode()}}
    if not read(*KUBE, "get", "namespace", "finance", "--ignore-not-found", "-o", "name"):
        run(*KUBE, "create", "namespace", "finance")
    run(*KUBE, "apply", "--server-side", "-f", "-", input=json.dumps(secret).encode())
    gateway_tls()
    gateway_acl()
    workloads = ("statefulset/operations", "deployment/gateway")
    existing = read(*KUBE, "get", *workloads, "--ignore-not-found", "-o", "name").splitlines()
    run(*KUBE, "apply", "-k", "k8s/hw6")
    if existing:
        # The local image tags are intentionally stable across builds.
        run(*KUBE, "rollout", "restart", *existing)
    for workload in workloads:
        run(*KUBE, "rollout", "status", workload, "--timeout=150s")
    run(*KUBE, "get", "pods", "-o", "wide")


def wait_for_backends(replicas=3):
    expected = {f"operations-{i}" for i in range(replicas)}
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            seen = []
            for _ in range(6):
                with urllib.request.urlopen("https://127.0.0.1:8086/health/ready", timeout=4, context=context()) as response:
                    pod = response.headers.get("X-Pod")
                    if pod == response.headers.get("X-Backend") and json.load(response)["ready"]:
                        seen.append(pod)
            if len(seen) == 6 and set(seen) == expected:
                print("Verified X-Backend = X-Pod:", " ".join(seen), flush=True)
                return
        except OSError:
            pass
        time.sleep(1)
    sys.exit(f"HAProxy did not reach exactly {replicas} pods. Check gateway and operations logs.")


def main():
    if not Path(KIND).is_file() or not shutil.which("kubectl"):
        sys.exit("Install kind and kubectl first. See docs/HW6.md.")
    OUT.mkdir(parents=True, exist_ok=True)
    tls.initialize()
    if CLUSTER not in read(KIND, "get", "clusters").splitlines():
        run(KIND, "create", "cluster", "--name", CLUSTER, "--config", "k8s/hw6/kind.yaml",
            "--kubeconfig", CONFIG, "--wait", "120s")
    else:
        run(KIND, "export", "kubeconfig", "--name", CLUSTER, "--kubeconfig", CONFIG)
    if not (ROOT / ".env").exists() or not {"db", "cache", "broker", "notifications"}.issubset(
            read("docker", "compose", "ps", "--status", "running", "--services").splitlines()):
        run(sys.executable, "scripts/start_hw5.py")
    else:
        run("docker", "compose", "up", "-d", "--wait", "--build", "--no-deps", "operations", "frontend")
        ensure_admin()
    connect_networks()
    load_images()
    deploy()
    wait_for_backends()
    print("Kubernetes ready: https://127.0.0.1:8086/ — HAProxy and 3 operations pods")


if __name__ == "__main__":
    main()
