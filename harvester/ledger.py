"""Build the ledger of a project: one record per dataset version (`instance_id`) ever seen in any harvest, with its
metadata, when and where it was listed, its copies, and how many of its files are in the file manifest.

    python -m harvester.ledger --project cmip5 --harvests harvests --out ledger/cmip5.jsonl.gz

The metadata of a version are those of its most recent record, preferring an original (`replica=false`) to a
replica; a dataset version is immutable in ESGF, so they do not depend on the harvest (the listing fields do, and
are kept per observation instead).
"""

from __future__ import annotations

import argparse
import collections
import glob
import gzip
import json
import logging
import os

from . import FORMAT

log = logging.getLogger("ledger")

# Fields that describe a listing (where, when, by whom), not the dataset version: kept per observation.
LISTING = {"id", "data_node", "index_node", "replica", "latest", "retracted", "score", "_version_", "_timestamp",
           "timestamp", "url", "access", "number_of_aggregations", "master_gateway", "dataset_id_template_"}


def as_bool(v):
    if isinstance(v, list):
        v = v[0] if v else None
    if isinstance(v, str):
        return {"true": True, "false": False}.get(v.lower())
    return v


def harvests_of(root: str, project: str):
    """(date, index, records path, summary) of the dataset harvests of a project, oldest first."""
    out = []
    for s in sorted(glob.glob(os.path.join(root, "*", project, "*", "datasets", "summary.json"))):
        d = os.path.dirname(s)
        date = s.split(os.sep)[-5]
        out.append((date, s.split(os.sep)[-3], os.path.join(d, "records.jsonl.gz"), json.load(open(s))))
    return sorted(out, key=lambda h: (h[0], h[1]))


def file_counts(root: str, project: str):
    """Per instance_id: distinct file names in the manifest, and the data nodes with file records."""
    names, nodes = collections.defaultdict(set), collections.defaultdict(set)
    for p in sorted(glob.glob(os.path.join(root, "*", project, "*", "files", "records.jsonl.gz"))):
        log.info("reading %s", p)
        with gzip.open(p, "rt", encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                iid = r["dataset_id"].split("|")[0]
                names[iid].add(r["title"])
                nodes[iid].add(r.get("data_node"))
    return {k: len(v) for k, v in names.items()}, {k: sorted(x for x in v if x) for k, v in nodes.items()}


def build(root: str, project: str, out: str, with_files: bool = True) -> dict:
    hs = harvests_of(root, project)
    if not hs:
        raise SystemExit(f"no dataset harvests of {project} under {root}")
    dates = sorted({h[0] for h in hs})
    last_date = dates[-1]
    led: dict[str, dict] = {}
    for date, index, path, summary in hs:
        log.info("%s %s %s", project, date, index)
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                iid = r["instance_id"]
                e = led.get(iid)
                if e is None:
                    e = led[iid] = {"format": FORMAT, "instance_id": iid, "master_id": r.get("master_id"),
                                    "version": str(r.get("version")), "project": project,
                                    "metadata": None, "_meta_rank": None, "observations": []}
                replica = as_bool(r.get("replica"))
                obs = {"harvest": date, "index": index, "index_node": r.get("index_node"),
                       "data_node": r.get("data_node"), "replica": replica, "latest": as_bool(r.get("latest")),
                       "retracted": as_bool(r.get("retracted")), "number_of_files": r.get("number_of_files"),
                       "size": r.get("size"), "timestamp": r.get("timestamp"), "snapshot": bool(summary.get("snapshot"))}
                e["observations"].append(obs)
                rank = (date, replica is False)  # later harvest first, then originals
                if e["_meta_rank"] is None or rank >= e["_meta_rank"]:
                    e["_meta_rank"] = rank
                    e["metadata"] = {k: v for k, v in r.items() if k not in LISTING}
    nfiles, fnodes = file_counts(root, project) if with_files else ({}, {})

    stats = collections.Counter()
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with gzip.open(out + ".tmp", "wt", encoding="utf-8") as w:
        for iid in sorted(led):
            e = led.pop(iid)
            del e["_meta_rank"]
            obs = e["observations"]
            seen = sorted({o["harvest"] for o in obs})
            copies = {}
            for o in obs:
                c = copies.setdefault(o["data_node"], {"data_node": o["data_node"], "replica": o["replica"],
                                                       "first_seen": o["harvest"], "last_seen": o["harvest"],
                                                       "indices": set(), "index_nodes": set()})
                c["first_seen"] = min(c["first_seen"], o["harvest"])
                c["last_seen"] = max(c["last_seen"], o["harvest"])
                c["indices"].add(o["index"])
                if o["index_node"]:
                    c["index_nodes"].add(o["index_node"])
            last = [o for o in obs if o["harvest"] == seen[-1]]
            e.update(
                first_seen=seen[0], last_seen=seen[-1], seen_in=seen,
                listed_in_last_harvest=seen[-1] == last_date,
                original_listed_in_last_harvest=any(o["harvest"] == last_date and o["replica"] is False for o in obs),
                latest=None if all(o["latest"] is None for o in last) else all(o["latest"] is not False for o in last),
                retracted=any(o["retracted"] for o in last),
                copies=[{**c, "indices": sorted(c["indices"]), "index_nodes": sorted(c["index_nodes"])}
                        for c in sorted(copies.values(), key=lambda c: (c["replica"] is not False, c["data_node"] or ""))],
                files_in_manifest=nfiles.get(iid, 0), file_data_nodes=fnodes.get(iid, []),
            )
            # observations last, for readability
            e["observations"] = e.pop("observations")
            w.write(json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n")
            stats["versions"] += 1
            stats["listed_in_last_harvest"] += e["listed_in_last_harvest"]
            stats["original_listed_in_last_harvest"] += e["original_listed_in_last_harvest"]
            stats["not_latest"] += e["latest"] is False
            stats["retracted"] += e["retracted"]
            stats["with_files_in_manifest"] += e["files_in_manifest"] > 0
            stats[f"first_seen {e['first_seen']}"] += 1
            stats[f"last_seen {e['last_seen']}"] += 1
    os.replace(out + ".tmp", out)
    summary = {"format": FORMAT, "project": project, "harvests": [{"date": d, "index": i, "records": s.get("records"),
                                                 "snapshot": bool(s.get("snapshot"))} for d, i, _, s in hs],
               "last_harvest": last_date, **dict(sorted(stats.items()))}
    json.dump(summary, open(out.replace(".jsonl.gz", "") + ".summary.json", "w"), indent=1)
    log.info("%s", summary)
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", required=True)
    ap.add_argument("--harvests", default="harvests")
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-files", action="store_true", help="do not read the file manifests")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    build(a.harvests, a.project, a.out, not a.no_files)


if __name__ == "__main__":
    main()
