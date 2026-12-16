#!/usr/bin/env python3
"""Check all three WAF rules through the real TLS listener, without writing data."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import time
from urllib.error import HTTPError

from client import Client


def probe(port, path, method="GET", media="application/json"):
    client = Client(port, wait_for_quota=False)
    try:
        response = client.open(path, method, {} if method == "POST" else None, {"Content-Type": media})
    except HTTPError as error:
        response = error
    with response:
        if response.headers.get("X-WAF-Rule"):
            assert response.headers.get_content_type() == "application/json"
            assert json.load(response)["error"]
        return response.status, response.headers


def expect(port, path, status, rule=None, **options):
    actual, headers = probe(port, path, **options)
    if actual == 429 and status != 429 and headers.get("X-WAF-Rule") == "ip-window":
        raise AssertionError(
            f"{port}: quota exhausted early at {path}. Keep this gateway idle for 61s "
            "and throughout the test, then retry. Check the limit if the failure persists."
        )
    assert (actual, headers.get("X-WAF-Rule")) == (status, rule), (port, path, actual, dict(headers))
    return headers


def verify(port):
    # Different paths exercise the same address quota, including the static handler.
    paths = ["/", "/styles.css", "/app.js", "/api", "/health/frontend", "/health/ready"]
    for i in range(10):
        expect(port, paths[i % len(paths)], 200)
    headers = expect(port, "/styles.css", 429, "ip-window")
    wait = int(headers["Retry-After"])
    assert 1 <= wait <= 60, wait
    print(f"{port}: 10 x 200, request 11 -> 429 ip-window, Retry-After {wait}s", flush=True)

    # Let the entire first group expire, then test the two contract rules.
    time.sleep(60.2)
    expect(port, "/api", 200)
    allowed = expect(port, "/operations", 405, "method", method="DELETE")
    assert allowed["Allow"] == "GET, POST"
    expect(port, "/operations", 415, "json", method="POST", media="text/plain")
    expect(port, "/operations", 401, method="POST", media="application/json; charset=utf-8")
    print(f"{port}: window reopened, DELETE collection -> 405, text/plain -> 415, JSON -> API 401",
          flush=True)

    # Four requests have used slots. Exactly six simultaneous reads can pass.
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: probe(port, "/api"), range(8)))
    codes = sorted(status for status, _ in results)
    assert codes == [200] * 6 + [429] * 2, codes
    assert all(h.get("X-WAF-Rule") == "ip-window" for s, h in results if s == 429)
    print(f"{port}: concurrent reads -> 6 x 200, 2 x 429; PASS HW8", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so the verification assertions are enabled.")
    parser = argparse.ArgumentParser(description=__doc__)
    targets = parser.add_mutually_exclusive_group()
    targets.add_argument("--with-kind", action="store_true", help="Also check the 8086 gateway")
    targets.add_argument("--port", type=int, default=8080, choices=[8080, 8086])
    parser.add_argument("--fresh", action="store_true", help="Start immediately after 60s of idle time")
    args = parser.parse_args()
    if not args.fresh:
        print("Waiting 61s for previous traffic to expire. Keep the gateways idle.", flush=True)
        time.sleep(61)
    ports = [8080, 8086] if args.with_kind else [args.port]
    with ThreadPoolExecutor(max_workers=len(ports)) as gateways:
        list(gateways.map(verify, ports))
