#!/usr/bin/env python3
"""Exercise real local TLS, edge ACL and server-side authorization. Clean up only our own data."""
import argparse
import copy
import http.client
import json
import secrets
import socket
import ssl
import subprocess
import urllib.error
import uuid

import tls
from client import Client, context
from start_hw6 import KUBE, read


def request(client, status, path, method="GET", body=None, headers=None):
    try:
        response = client.open(path, method, body, headers)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        assert response.status == status, (method, path, response.status, status)
        return json.load(response)


def check_tls(port):
    for version in (ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3):
        ctx = context()
        ctx.minimum_version = ctx.maximum_version = version
        with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
            with ctx.wrap_socket(raw, server_hostname="127.0.0.1") as peer:
                assert peer.getpeercert()["serialNumber"] == tls.serial()
                print(port, peer.version(), "trusted CA, IP SAN, serial", tls.serial())
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", "/operations")
        assert conn.getresponse().status == 400
    finally:
        conn.close()
    guest = Client(port)
    assert request(guest, 200, "/health/ready")["ready"]
    request(guest, 401, "/operations")
    request(guest, 401, "/users")
    request(guest, 401, "/auth/login", "POST", {"username": "admin", "password": secrets.token_hex(18)})
    print(port, "HTTP rejected 400, HTTPS ready 200, guest and invalid login 401")


def check_acl(kind):
    cid = read("docker", "compose", "ps", "-q", "frontend")
    project = read("docker", "inspect", "-f", '{{index .Config.Labels "com.docker.compose.project"}}', cid)
    image = read("docker", "compose", "images", "-q", "operations").splitlines()[0]
    # The probe has no finance credentials and is not the Docker host's gateway.
    code = """
import ssl, urllib.request, urllib.error
ctx = ssl.create_default_context(cafile='/ca.crt')
for path in ('/', '/health/frontend', '/operations', '/auth/login'):
    req=urllib.request.Request('https://frontend:8080'+path, headers={
        'X-Forwarded-For':'172.29.10.1', 'X-Real-IP':'127.0.0.1'})
    try:
        urllib.request.urlopen(req, context=ctx, timeout=5)
    except urllib.error.HTTPError as error:
        assert error.code == 403, (path, error.code)
    else:
        raise AssertionError('unlisted peer was allowed')
"""
    subprocess.run(["docker", "run", "--rm", "-i", "--network", project + "_edge",
                    "-v", str(tls.CA / "ca.crt") + ":/ca.crt:ro",
                    "--entrypoint", "python", image, "-"], input=code.encode(), check=True)
    print("Compose ACL: unlisted container 403 on UI, health, API and login, forwarding headers ignored")
    if kind:
        # A request from the pod IP is outside the permitted Docker subnet.
        pod_ip = read(*KUBE, "get", "pods", "-l", "app=gateway", "-o", "jsonpath={.items[0].status.podIP}")
        result = subprocess.run([*KUBE, "exec", "deployment/gateway", "-c", "frontend", "--",
                                 "wget", "--no-check-certificate", "-O", "/dev/null", "-T", "4",
                                 "https://" + pod_ip + ":8080/health/ready"],
                                capture_output=True, text=True)
        assert result.returncode and "403" in result.stderr, result.stderr
        print("kind ACL: unlisted pod IP", pod_ip, "403")


def check_roles(port):
    admin = Client(8080).login()
    name = "test-" + uuid.uuid4().hex[:12]
    password = secrets.token_urlsafe(24)
    access = {"username": name, "password": password, "role": "viewer"}
    payload = {"amount": "7.20", "kind": "expense", "category": name}
    account = operation = None
    try:
        before = admin.json("/operations")
        actor = admin.json("/auth/me")
        assert actor["role"] == "admin"
        request(admin, 409, "/users/" + actor["id"], "PUT", {"role": "viewer"})
        request(admin, 403, "/users", "POST", access, {"X-Kopilka": ""})
        request(admin, 403, "/users", "POST", access, {"Sec-Fetch-Site": "cross-site"})
        request(admin, 400, "/users", "POST", {**access, "role": "unknown"})
        account = request(admin, 201, "/users", "POST", access)
        endpoint = "/users/" + account["id"]
        request(admin, 409, "/users", "POST", access)
        users = admin.json("/users")["users"]
        assert users and all(set(user) == {"id", "username", "role", "permissions"} for user in users)
        reader = Client(port).login(name, password)
        token = next(iter(reader.jar))
        assert token.secure and token.has_nonstandard_attr("HttpOnly") and token.get_nonstandard_attr("SameSite") == "Strict"
        assert reader.json("/operations") == before
        request(reader, 403, "/users")
        request(reader, 403, endpoint, "PUT", {"role": "admin"})
        request(reader, 403, "/operations", "POST", payload)
        print("admin: create 201, duplicate and self-demotion 409, missing CSRF header 403")
        print("viewer: read 200, create, user list and self-promotion 403")
        request(admin, 200, endpoint, "PUT", {"role": "editor"})
        request(reader, 401, "/operations")
        editor = Client(port).login(name, password)
        operation = request(editor, 201, "/operations", "POST", payload)
        path = "/operations/" + operation["id"]
        assert request(editor, 200, path, "PUT", {**payload, "amount": "8.00"})["amount"] == "8.00"
        request(editor, 403, path, "DELETE")
        request(editor, 403, "/users", "POST", access)
        # Fill the cache before demotion. Neither a revoked session nor a guest may read it.
        assert editor.json(path)["amount"] == "8.00"
        request(admin, 200, endpoint, "PUT", {"role": "viewer"})
        request(editor, 401, path)
        request(Client(port), 401, path)
        viewer = Client(port).login(name, password)
        request(viewer, 403, path, "PUT", payload)
        request(viewer, 403, path, "DELETE")
        assert viewer.json(path)["amount"] == "8.00"
        replay = Client(port)
        for morsel in viewer.jar:
            replay.jar.set_cookie(copy.copy(morsel))
        viewer.logout()
        request(replay, 401, path)
        again = Client(port).login(name, password)
        request(admin, 200, endpoint, "DELETE")
        account = None
        request(again, 401, "/auth/me")
        request(admin, 200, path, "DELETE")
        operation = None
        assert admin.json("/operations") == before
        print("editor: create 201, edit 200, delete and manage users 403")
        print("revoked session after role change, logout and account removal: 401, including cached reads")
        print("admin: delete operation 200, original ledger preserved")
    finally:
        try:
            if operation:
                admin.json("/operations/" + operation["id"], "DELETE")
            if account:
                admin.json("/users/" + account["id"], "DELETE")
        finally:
            admin.logout()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-kind", action="store_true", help="Also test 8086 and shared sessions")
    args = parser.parse_args()
    check_tls(8080)
    if args.with_kind:
        check_tls(8086)
    check_acl(args.with_kind)
    check_roles(8086 if args.with_kind else 8080)
    print("PASS HW7")
