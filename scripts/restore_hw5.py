#!/usr/bin/env python3
"""Restore a verified dump into a new database on the isolated restore instance."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import uuid

ROOT = Path(__file__).resolve().parents[1]


def compose(*args):
    return subprocess.check_output(["docker", "compose", *args], cwd=ROOT, text=True, timeout=120).strip()


def restore(name, prefix="restored"):
    if not re.fullmatch(r"finance-[A-Za-z0-9-]+\.dump", name):
        raise ValueError("Expected a finance-*.dump archive")
    compose("--profile", "restore", "up", "-d", "--wait", "db-restore")

    def run(*args):
        return compose("exec", "-T", "db-restore", *args)

    # The host user may not own these 0600 files. Read both on the read-only mount.
    archive = "/backups/" + name
    checksum = run("sha256sum", archive).split()[0]
    if run("cat", archive + ".sha256") != f"{checksum}  {name}":
        raise ValueError(f"Checksum or archive name mismatch for {name}")
    run("sh", "/backup/check-dump.sh", archive, "--allow-legacy")
    database = prefix + "_" + uuid.uuid4().hex
    run("createdb", "-U", "finance", database)
    run("pg_restore", "--exit-on-error", "--single-transaction", "--no-owner", "--no-acl",
        "-U", "finance", "-d", database, archive)
    return database, checksum


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    archive = args.archive
    if archive.parent.resolve() != (ROOT / "backups").resolve():
        parser.error("Use an archive from this project's backups directory")
    try:
        database, checksum = restore(archive.name)
    except ValueError as error:
        parser.error(str(error))
    rows = compose("exec", "-T", "db-restore", "psql", "-U", "finance", "-d", database,
                   "-tAc", "SELECT count(*) FROM public.operations")
    print(json.dumps({"database": database, "operations": int(rows), "archive": archive.name, "sha256": checksum}, indent=2))


if __name__ == "__main__":
    main()
