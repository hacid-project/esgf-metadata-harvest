"""Restore the harvests and probes of a published release (a version of the Zenodo record) into `harvests/` and
`probes/`, so that a new harvest is incremental and the new ledgers cover every earlier harvest.

    python -m harvester.restore --record <Zenodo record id of the version>

Files already present with the same checksum are kept; a present file that differs stops the restore (unless
`--overwrite`). The ledgers and the README of the release are not restored: they are rebuilt.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re

import requests

HARVEST = re.compile(r"^harvest_(\d{4}-\d{2}-\d{2})_([^_]+)_([^_]+)_(datasets|files)\.(jsonl\.gz|summary\.json)$")
PROBES = re.compile(r"^probes_(\d{4}-\d{2}-\d{2})_([^_]+)\.(jsonl|summary\.json)$")


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def target(name: str, harvests: str, probes: str) -> str | None:
    m = HARVEST.match(name)
    if m:
        date, project, index, kind, ext = m.groups()
        return os.path.join(harvests, date, project, index, kind,
                            "records.jsonl.gz" if ext == "jsonl.gz" else "summary.json")
    m = PROBES.match(name)
    if m:
        date, project, ext = m.groups()
        return os.path.join(probes, date, f"{project}.{ext}")
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--record", required=True, help="Zenodo record id of the release (a version, not the concept)")
    ap.add_argument("--harvests", default="harvests")
    ap.add_argument("--probes", default="probes")
    ap.add_argument("--sandbox", action="store_true")
    ap.add_argument("--overwrite", action="store_true")
    a = ap.parse_args(argv)
    base = "https://sandbox.zenodo.org" if a.sandbox else "https://zenodo.org"
    rec = requests.get(f"{base}/api/records/{a.record}", timeout=120)
    rec.raise_for_status()
    rec = rec.json()
    print(f"record {a.record}: {rec['metadata'].get('title')} (version {rec['metadata'].get('version')})")
    for f in sorted(rec["files"], key=lambda f: f["key"]):
        dst = target(f["key"], a.harvests, a.probes)
        if dst is None:
            print(f"skipped    {f['key']}")
            continue
        digest = f["checksum"].removeprefix("md5:")
        if os.path.exists(dst):
            if md5(dst) == digest:
                print(f"present    {f['key']}")
                continue
            if not a.overwrite:
                raise SystemExit(f"{dst} exists and differs from {f['key']} (use --overwrite)")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with requests.get(f["links"]["self"], stream=True, timeout=600) as r:
            r.raise_for_status()
            with open(dst + ".tmp", "wb") as w:
                for chunk in r.iter_content(1 << 20):
                    w.write(chunk)
        if md5(dst + ".tmp") != digest:
            os.remove(dst + ".tmp")
            raise SystemExit(f"checksum mismatch for {f['key']}")
        os.replace(dst + ".tmp", dst)
        print(f"restored   {f['key']} -> {dst}")


if __name__ == "__main__":
    main()
