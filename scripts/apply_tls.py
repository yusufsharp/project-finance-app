#!/usr/bin/env python3
"""Reload the current certificate and verify the actual HTTPS endpoints before retiring the old one."""
import argparse
import socket
import time

from client import context
from start_hw6 import KUBE, gateway_tls, run
import tls


def confirm(port):
    deadline = time.monotonic() + 40
    ctx = context()
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=4) as raw:
                with ctx.wrap_socket(raw, server_hostname="localhost") as conn:
                    if conn.getpeercert()["serialNumber"] == tls.serial():
                        print(f"{port}: {conn.version()}, verified serial {tls.serial()}", flush=True)
                        return
        except OSError:
            pass
        time.sleep(1)
    raise RuntimeError(f"Certificate not active on port {port}. Do not retire the previous certificate yet.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-kind", action="store_true", help="Reload both local gateways")
    args = parser.parse_args()
    context().load_cert_chain(tls.TLS / "tls.crt", tls.TLS / "tls.key")
    tls.openssl("verify", "-CAfile", "ca.crt", "-CRLfile", "ca.crl", "-crl_check",
                "-verify_ip", "127.0.0.1", "-purpose", "sslserver", tls.TLS / "tls.crt")
    nginx = ("docker", "compose", "exec", "-T", "frontend", "nginx")
    run(*nginx, "-t")
    run(*nginx, "-s", "reload")
    confirm(8080)
    if args.with_kind:
        gateway_tls()
        run(*KUBE, "rollout", "restart", "deployment/gateway")
        run(*KUBE, "rollout", "status", "deployment/gateway", "--timeout=90s")
        confirm(8086)


if __name__ == "__main__":
    main()
