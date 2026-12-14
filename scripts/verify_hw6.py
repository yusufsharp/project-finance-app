#!/usr/bin/env python3
"""Compare the same read-only k6 workload on three and two pods, then restore three."""
from start_hw6 import KUBE, run, wait_for_backends


def verify_pool(replicas):
    run(*KUBE, "rollout", "status", "statefulset/operations", "--timeout=120s")
    wait_for_backends(replicas)
    run(*KUBE, "get", "pods", "-o", "wide")
    run("sh", "scripts/load_hw6.sh", str(replicas))


def main():
    verify_pool(3)
    run(*KUBE, "scale", "statefulset/operations", "--current-replicas=3", "--replicas=2")
    try:
        run(*KUBE, "wait", "--for=delete", "pod/operations-2", "--timeout=60s")
        verify_pool(2)
    finally:
        run(*KUBE, "scale", "statefulset/operations", "--current-replicas=2", "--replicas=3")
        run(*KUBE, "rollout", "status", "statefulset/operations", "--timeout=120s")
        wait_for_backends()
        run(*KUBE, "get", "pods", "-o", "wide")
    print("PASS: verified balanced reads on 3 and 2 pods, then restored all 3")


if __name__ == "__main__":
    main()
