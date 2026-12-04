"""Import a CCKG snapshot (a search answer of CEDA's index node, archived on Zenodo) as a harvest:
`harvests/<date>/<project>/<index>/datasets/{records.jsonl.gz,summary.json}`, in the same form as the harvests.

    python -m harvester.snapshots --config config/config.yaml --project cmip5 --out harvests/2024-09-18/cmip5/ceda/datasets
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import io
import json
import logging
import os
import re
import tarfile

import requests
import yaml

from . import FORMAT

log = logging.getLogger("snapshots")


def download(record: int, name: str, cache: str) -> str:
    os.makedirs(cache, exist_ok=True)
    path = os.path.join(cache, f"{record}-{name}")
    if not os.path.exists(path):
        meta = requests.get(f"https://zenodo.org/api/records/{record}", timeout=120).json()
        f = next(f for f in meta["files"] if f["key"] == name)
        log.info("downloading %s", f["links"]["self"])
        with requests.get(f["links"]["self"], stream=True, timeout=600) as r:
            r.raise_for_status()
            with open(path + ".tmp", "wb") as w:
                for chunk in r.iter_content(1 << 20):
                    w.write(chunk)
        algo, _, digest = f["checksum"].partition(":")
        h = hashlib.new(algo)
        with open(path + ".tmp", "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != digest:
            raise SystemExit(f"checksum mismatch for {name}")
        os.replace(path + ".tmp", path)
    return path


def answers(path: str):
    """The Solr JSON answers in a snapshot file: one JSON (optionally gzipped), or a tar of pages."""
    if tarfile.is_tarfile(path):
        with tarfile.open(path) as t:
            members = [m for m in t.getmembers() if m.isfile() and m.name.endswith(".json")]
            members.sort(key=lambda m: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", m.name)])
            for m in members:
                yield os.path.basename(m.name), json.load(t.extractfile(m))
    else:
        opener = gzip.open if path.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8") as f:
            yield os.path.basename(path), json.load(f)


def import_snapshot(snap: dict, out: str, cache: str) -> dict:
    path = download(snap["zenodo"], snap["file"], cache)
    os.makedirs(out, exist_ok=True)
    seen, dup, pages = set(), 0, []
    with gzip.open(os.path.join(out, "records.jsonl.gz.tmp"), "wt", encoding="utf-8") as w:
        for name, a in answers(path):
            docs = a["response"]["docs"]
            pages.append({"file": name, "numFound": a["response"]["numFound"], "docs": len(docs),
                          "start": a["response"].get("start"),
                          "shards": a.get("responseHeader", {}).get("params", {}).get("shards")})
            for d in docs:
                if d["id"] in seen:
                    dup += 1
                    continue
                seen.add(d["id"])
                w.write(json.dumps(d, ensure_ascii=False, separators=(",", ":")) + "\n")
    os.replace(os.path.join(out, "records.jsonl.gz.tmp"), os.path.join(out, "records.jsonl.gz"))
    summary = {
        "format": FORMAT, "project": snap["project"], "index": snap["index"], "index_url": snap["index_url"], "type": "Dataset",
        "query": snap["query"], "snapshot": True, "date": snap["date"],
        "source": f"https://doi.org/10.5281/zenodo.{snap['zenodo']}", "source_file": snap["file"],
        "imported": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "records": len(seen), "duplicates": dup, "pages": pages,
    }
    json.dump(summary, open(os.path.join(out, "summary.json"), "w"), indent=1)
    log.info("%s %s: %d records (%d duplicates)", snap["project"], snap["date"], len(seen), dup)
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config/config.yaml")
    ap.add_argument("--project", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cache", default="downloads")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = yaml.safe_load(open(a.config))
    snap = next(s for s in cfg["snapshots"] if s["project"] == a.project)
    import_snapshot(snap, a.out, a.cache)


if __name__ == "__main__":
    main()
