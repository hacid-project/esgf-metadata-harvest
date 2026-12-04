"""Upload a release to a Zenodo draft. It never publishes: review the draft and publish it in the web interface.

    export ZENODO_TOKEN=...            # a personal token with the deposit:write scope
    python -m harvester.zenodo --release release/2026-12-04 --version 2026-12-04            # new record
    python -m harvester.zenodo --release release/2027-03-01 --version 2027-03-01 \\
        --new-version-of <record id>   # new version: the files of the earlier harvests are kept, same-named ones replaced
    # --sandbox: https://sandbox.zenodo.org (token of the sandbox)

The metadata are config/zenodo.json, with `version` set to --version.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os

import requests

from . import RELEASE_VERSION


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Zenodo:
    def __init__(self, base: str, token: str):
        self.base = base.rstrip("/")
        self.s = requests.Session()
        self.s.headers["Authorization"] = f"Bearer {token}"

    def call(self, method, url, **kw):
        r = self.s.request(method, url if url.startswith("http") else self.base + url, timeout=kw.pop("timeout", 300), **kw)
        if r.status_code >= 400:
            raise SystemExit(f"{method} {url}: HTTP {r.status_code}: {r.text[:500]}")
        return r.json() if r.content else None

    def new_draft(self):
        return self.call("POST", "/api/deposit/depositions", json={})

    def new_version_draft(self, record_id):
        d = self.call("POST", f"/api/deposit/depositions/{record_id}/actions/newversion")
        latest = d.get("links", {}).get("latest_draft")
        return self.call("GET", latest) if latest else d

    def upload(self, draft, path, existing):
        name = os.path.basename(path)
        local = md5(path)
        if name in existing:
            if existing[name]["checksum"].removeprefix("md5:") == local:
                print(f"unchanged  {name}")
                return
            self.call("DELETE", existing[name]["links"]["self"])
        with open(path, "rb") as f:
            r = self.call("PUT", f"{draft['links']['bucket']}/{name}", data=f, timeout=24 * 3600,
                          headers={"Content-Type": "application/octet-stream"})
        remote = r.get("checksum", "").removeprefix("md5:")
        if remote != local:
            raise SystemExit(f"checksum mismatch after upload of {name}: {remote} != {local}")
        print(f"uploaded   {name} ({os.path.getsize(path):,} bytes)")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--release", required=True, help="directory made by harvester.release")
    ap.add_argument("--version", required=True)
    ap.add_argument("--metadata", default="config/zenodo.json")
    ap.add_argument("--new-version-of", metavar="RECORD_ID", help="make a new version of this record")
    ap.add_argument("--draft", metavar="DEPOSITION_ID", help="resume uploading to this existing draft")
    ap.add_argument("--sandbox", action="store_true")
    a = ap.parse_args(argv)
    if not RELEASE_VERSION.match(a.version):
        raise SystemExit(f"version {a.version!r}: expected YYYY-MM-DD or YYYY-MM-DD.N")
    token = os.environ.get("ZENODO_TOKEN")
    if not token:
        raise SystemExit("set ZENODO_TOKEN")
    z = Zenodo("https://sandbox.zenodo.org" if a.sandbox else "https://zenodo.org", token)
    names = [n for n in open(os.path.join(a.release, "FILES")).read().split() if n]
    if a.draft:
        draft = z.call("GET", f"/api/deposit/depositions/{a.draft}")
    elif a.new_version_of:
        draft = z.new_version_draft(a.new_version_of)
    else:
        draft = z.new_draft()
    print(f"draft {draft['id']}: {draft['links']['html']}")
    meta = json.load(open(a.metadata))
    meta["version"] = a.version
    z.call("PUT", f"/api/deposit/depositions/{draft['id']}", json={"metadata": meta})
    existing = {f["filename"]: f for f in z.call("GET", f"/api/deposit/depositions/{draft['id']}/files")}
    for n in names:
        z.upload(draft, os.path.join(a.release, n), existing)
    print(f"done; not published. Review and publish: {draft['links']['html']}")


if __name__ == "__main__":
    main()
