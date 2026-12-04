"""Availability probes: for each data node listed in a harvest of a project, a few dataset versions are drawn
(seeded by the project, the harvest date and the node, so a probe can be repeated), one file of each is looked up through the index that
listed it, and its HTTPServer URL is tried with a ranged GET of one byte. A node is serving if at least 80% of its
probes get 200 or 206, partly serving if some do.

    python -m harvester.probes --config config/config.yaml --project cmip5 --date 2026-12-04 \
        --harvests harvests --out probes/2026-12-04/cmip5.jsonl
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import glob
import gzip
import json
import logging
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor

import requests
import yaml

from . import FORMAT
from .harvest import make_index

log = logging.getLogger("probes")


def http_url(file_doc: dict):
    for u in file_doc.get("url", []):
        parts = u.split("|")
        if len(parts) == 3 and parts[2] == "HTTPServer":
            return parts[0]
    return None


def probe_url(url: str, timeout: int) -> dict:
    t0 = time.monotonic()
    try:
        r = requests.get(url, headers={"Range": "bytes=0-0"}, timeout=timeout, allow_redirects=True, stream=True)
        r.close()
        return {"status": r.status_code, "final_url": r.url if r.url != url else None,
                "redirects": len(r.history), "seconds": round(time.monotonic() - t0, 2),
                "serves": r.status_code in (200, 206)}
    except requests.RequestException as e:
        return {"status": None, "error": f"{type(e).__name__}: {str(e)[:200]}",
                "seconds": round(time.monotonic() - t0, 2), "serves": False}


def run(cfg: dict, project: str, date: str, root: str, out: str) -> dict:
    per_node = cfg["probes"]["per_data_node"]
    timeout = cfg["probes"]["timeout"]
    by_node = collections.defaultdict(list)
    for s in sorted(glob.glob(os.path.join(root, date, project, "*", "datasets", "records.jsonl.gz"))):
        index = s.split(os.sep)[-3]
        with gzip.open(s, "rt", encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                by_node[r["data_node"]].append((r.get("latest") is not False, r["id"], index))
    indices = {}

    def probe_node(node):
        cands = sorted(set(by_node[node]))
        latest = [c for c in cands if c[0]] or cands
        rng = random.Random(f"{project}/{date}/{node}")  # per node: repeatable whatever the thread order
        picks = rng.sample(latest, min(per_node, len(latest)))
        results = []
        for _, dsid, index in picks:
            idx = indices.setdefault(index, make_index(index, cfg))
            res = {"project": project, "harvest": date, "data_node": node, "dataset_id": dsid, "index": index,
                   "checked": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
            try:
                d = idx.get({"type": "File", "dataset_id": dsid, "limit": 1})
                docs = d["response"]["docs"]
                res["files_listed"] = d["response"]["numFound"]
            except Exception as e:  # noqa: BLE001
                docs, res["search_error"] = [], str(e)[:300]
            if docs:
                res["file"] = docs[0].get("title")
                url = http_url(docs[0])
                res["url"] = url
                res["access"] = sorted({u.split("|")[-1] for u in docs[0].get("url", [])})
                res.update(probe_url(url, timeout) if url else {"serves": False, "error": "no HTTPServer URL"})
            else:
                res.update(serves=False, error=res.get("search_error", "no file record"))
            results.append(res)
        return results

    nodes = sorted(by_node)
    log.info("%s %s: %d data nodes", project, date, len(nodes))
    with ThreadPoolExecutor(max_workers=8) as ex:
        allres = [r for rs in ex.map(probe_node, nodes) for r in rs]
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w") as w:
        for r in allres:
            w.write(json.dumps(r, ensure_ascii=False) + "\n")
    nodesum = {}
    for n in nodes:
        rs = [r for r in allres if r["data_node"] == n]
        nodesum[n] = {"datasets_listed": len(by_node[n]), "probes": len(rs), "serving": sum(r["serves"] for r in rs),
                      "statuses": sorted({str(r.get("status") or r.get("error", ""))[:60] for r in rs})}
    def cls(s):
        if s["probes"] and s["serving"] >= 0.8 * s["probes"]:
            return "serving"
        return "partly_serving" if s["serving"] else "not_serving"

    summary = {"format": FORMAT, "project": project, "harvest": date, "per_data_node": per_node,
               "classes": "serving: at least 80% of the probes got 200/206; partly: some; not: none",
               "data_nodes": nodesum,
               **{f"{c}_nodes": sorted(n for n, s in nodesum.items() if cls(s) == c)
                  for c in ("serving", "partly_serving", "not_serving")}}
    json.dump(summary, open(out.replace(".jsonl", "") + ".summary.json", "w"), indent=1)
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config/config.yaml")
    ap.add_argument("--project", required=True)
    ap.add_argument("--date", required=True)
    ap.add_argument("--harvests", default="harvests")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    s = run(yaml.safe_load(open(a.config)), a.project, a.date, a.harvests, a.out)
    for n, v in s["data_nodes"].items():
        print(f"{n}\t{v['datasets_listed']}\t{v['serving']}/{v['probes']}\t{'; '.join(v['statuses'])}")


if __name__ == "__main__":
    main()
