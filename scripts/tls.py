#!/usr/bin/env python3
"""Local CA for the two HTTPS gateways. Keep the CA key out of Docker and Kubernetes."""
import argparse
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output" / "hw7"
CA = OUT / "pki"
TLS = OUT / "tls"
CONFIG = """[ca]
default_ca = local
[local]
database = index.txt
new_certs_dir = issued
certificate = ca.crt
private_key = ca.key
serial = serial
default_md = sha256
default_days = 90
default_crl_days = 30
unique_subject = no
policy = names
x509_extensions = server
[names]
commonName = supplied
[server]
basicConstraints = critical,CA:false
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = DNS:localhost,IP:127.0.0.1,DNS:frontend,DNS:finance-hw6-control-plane
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid,issuer
"""


def openssl(*args):
    return subprocess.check_output(["openssl", *args], cwd=CA, text=True).strip()


def serial():
    return openssl("x509", "-in", TLS / "tls.crt", "-noout", "-serial").split("=")[1]


def crl():
    openssl("ca", "-config", "ca.cnf", "-gencrl", "-out", "ca.crl.new")
    (CA / "ca.crl.new").replace(CA / "ca.crl")
    bundle = CA / "trusted.pem.new"
    bundle.write_bytes((CA / "ca.crt").read_bytes() + (CA / "ca.crl").read_bytes())
    bundle.replace(CA / "trusted.pem")


def issue():
    with tempfile.TemporaryDirectory(dir=OUT) as work:
        key, crt, req = (Path(work) / name for name in ("tls.key", "tls.crt", "server.csr"))
        openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-out", key)
        openssl("req", "-new", "-key", key, "-subj", "/CN=localhost", "-out", req)
        openssl("ca", "-batch", "-config", "ca.cnf", "-in", req, "-out", crt, "-notext")
        openssl("verify", "-CAfile", "ca.crt", "-verify_ip", "127.0.0.1", "-purpose", "sslserver", crt)
        key.chmod(0o600)
        key.replace(TLS / "tls.key")
        crt.replace(TLS / "tls.crt")


def initialize():
    old = os.umask(0o077)
    try:
        OUT.mkdir(parents=True, exist_ok=True)
        for directory in (CA, TLS):
            directory.mkdir(mode=0o700, exist_ok=True)
            directory.chmod(0o700)
        if not (CA / "ca.key").exists():
            if (CA / "ca.crt").exists() or (TLS / "tls.crt").exists():
                raise RuntimeError("CA key missing. Restore the CA or explicitly replace the trust anchor.")
            (CA / "issued").mkdir()
            (CA / "index.txt").touch()
            (CA / "serial").write_text("01" + secrets.token_hex(15) + "\n")
            (CA / "ca.cnf").write_text(CONFIG)
            openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                    "-nodes", "-days", "1095", "-subj", "/CN=Kopilka local lab CA",
                    "-addext", "basicConstraints=critical,CA:true,pathlen:0",
                    "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                    "-keyout", "ca.key", "-out", "ca.crt")
        crl()
        (CA / "ca.crt").chmod(0o644)  # Only the public root is mounted in k6.
        if not (TLS / "tls.crt").exists():
            issue()
        if not (TLS / "tls.key").exists():
            raise RuntimeError("Missing server key. Issue a replacement before deployment.")
    finally:
        os.umask(old)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["init", "rotate", "revoke", "crl"])
    parser.add_argument("serial", nargs="?")
    parser.add_argument("--compromised", action="store_true", help="Mark a leaked server key")
    args = parser.parse_args()
    os.umask(0o077)
    if args.command == "init":
        initialize()
    elif args.command == "rotate":
        print("Previous serial:", serial(), flush=True)
        issue()
    elif args.command == "revoke":
        code = (args.serial or "").upper()
        if not re.fullmatch(r"[A-F0-9]+", code) or not (CA / "issued" / (code + ".pem")).is_file():
            parser.error("Supply a certificate serial issued by this CA.")
        if code == serial():
            parser.error("Replace the active certificate before revocation.")
        openssl("ca", "-config", "ca.cnf", "-revoke", "issued/" + code + ".pem",
                "-crl_reason", "keyCompromise" if args.compromised else "superseded")
        crl()
    else:
        crl()
    print("Current serial:", serial())


if __name__ == "__main__":
    main()
