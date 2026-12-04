"""Harvest the dataset or file records of one project from one index into
`<out>/records.jsonl.gz` plus `<out>/summary.json`.

Resumable: each slice is written to `<out>/parts/` when complete, and skipped on a rerun.

    python -m harvester.harvest --config config/config.yaml --project cmip5 --index nci --type Dataset \
        --out harvests/2026-12-04/cmip5/nci/datasets
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import logging
import os
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed

import yaml

from .esgsearch import Index, fetch_slice, plan_slices

log = logging.getLogger("harvest")


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def slice_key(query: dict) -> str:
    return hashlib.sha1(json.dumps(query, sort_keys=True).encode()).hexdigest()[:16]


def make_index(name: str, cfg: dict) -> Index:
    c = cfg["indices"][name]
    return Index(name=name, url=c["url"], supports_fields=c.get("supports_fields", True),
                 supports_replica_filter=c.get("supports_replica_filter", True),
                 min_interval=c.get("min_interval", 0.0), require_shards=c.get("require_shards", True))


def harvest(cfg: dict, project: str, index_name: str, rtype: str, out: str, max_slice: int | None = None,
            extra: dict | None = None, accept_incomplete: bool = False) -> dict:
    pcfg = cfg["projects"][project]
    index = make_index(index_name, cfg)
    workers = cfg["indices"][index_name].get("workers", 2)
    max_slice = max_slice or cfg["indices"][index_name].get("max_slice") or cfg.get("max_slice", 50000)
    query = {"type": rtype, **pcfg["query"], **(extra or {})}
    fields = cfg["file_fields"] if rtype == "File" else None
    project_doc = (lambda d: {k: d[k] for k in fields if k in d}) if fields else None

    parts = os.path.join(out, "parts")
    os.makedirs(parts, exist_ok=True)
    started = now()
    plan_file = os.path.join(out, "plan.json")
    if os.path.exists(plan_file):
        plan = json.load(open(plan_file))
    else:
        total = index.count(query)
        log.info("%s %s %s: %d records; planning slices of <= %d", project, index_name, rtype, total, max_slice)
        plan = {"query": query, "total": total, "planned": now(),
                "slices": [{"query": q, "count": n, "key": slice_key(q)}
                           for q, n in plan_slices(index, query, pcfg["split"][rtype], max_slice, total)]}
        json.dump(plan, open(plan_file, "w"), indent=1)
    log.info("%d slices", len(plan["slices"]))

    def run(s):
        path = os.path.join(parts, s["key"])
        if os.path.exists(path + ".json"):
            done = json.load(open(path + ".json"))
            if done["complete"] or accept_incomplete:
                return done
            log.info("retrying the incomplete slice %s", s["query"])
        t0 = dt.datetime.now(dt.timezone.utc)
        docs, report = fetch_slice(index, s["query"], fields, project_doc)
        with gzip.open(path + ".jsonl.gz.tmp", "wt", encoding="utf-8") as f:
            for d in docs:
                f.write(json.dumps(d, ensure_ascii=False, separators=(",", ":")) + "\n")
        os.replace(path + ".jsonl.gz.tmp", path + ".jsonl.gz")
        report.update(key=s["key"], started=t0.isoformat(timespec="seconds"), finished=now(),
                      seconds=round((dt.datetime.now(dt.timezone.utc) - t0).total_seconds(), 1))
        json.dump(report, open(path + ".json.tmp", "w"), indent=1)
        os.replace(path + ".json.tmp", path + ".json")
        return report

    reports, failed = {}, []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(run, s): s for s in plan["slices"]}
        for i, fut in enumerate(as_completed(futs), 1):
            s = futs[fut]
            try:
                r = fut.result()
                reports[s["key"]] = r
                if i % 10 == 0 or i == len(futs):
                    log.info("%s %s %s: %d/%d slices", project, index_name, rtype, i, len(futs))
            except Exception as e:  # noqa: BLE001 - recorded, the slice is retried on the next run
                log.error("slice %s failed: %s", s["query"], e)
                failed.append({"query": s["query"], "error": str(e)})
    if failed:
        raise SystemExit(f"{len(failed)} slices failed; rerun to resume: {failed[:3]}")
    incomplete = [r["query"] for r in reports.values() if not r["complete"]]
    if incomplete and not accept_incomplete:
        raise SystemExit(f"{len(incomplete)} slices incomplete (rerun to retry them, or pass --accept-incomplete):"
                         f" {incomplete[:3]}")

    # gzip members concatenate into one valid gzip stream
    records = os.path.join(out, "records.jsonl.gz")
    with open(records + ".tmp", "wb") as w:
        for s in plan["slices"]:
            with open(os.path.join(parts, s["key"] + ".jsonl.gz"), "rb") as r:
                shutil.copyfileobj(r, w)
    os.replace(records + ".tmp", records)
    rs = [reports[s["key"]] for s in plan["slices"]]
    summary = {
        "project": project, "index": index_name, "index_url": index.url, "type": rtype, "query": query,
        "fields": fields if index.supports_fields else None,
        "projected_fields": fields if (fields and not index.supports_fields) else None,
        "planned": plan["planned"], "total_at_planning": plan["total"], "started": started, "finished": now(),
        "slices": len(rs), "records": sum(r["records"] for r in rs),
        "incomplete_slices": [r for r in rs if not r["complete"]],
        "slice_reports": rs,
    }
    json.dump(summary, open(os.path.join(out, "summary.json"), "w"), indent=1)
    log.info("%s %s %s: %d records (%d at planning), %d incomplete slices", project, index_name, rtype,
             summary["records"], plan["total"], len(summary["incomplete_slices"]))
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config/config.yaml")
    ap.add_argument("--project", required=True)
    ap.add_argument("--index", required=True)
    ap.add_argument("--type", choices=["Dataset", "File"], required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-slice", type=int)
    ap.add_argument("--accept-incomplete", action="store_true",
                    help="write the records even if some slices stay incomplete (listed in summary.json)")
    ap.add_argument("--filter", action="append", default=[], metavar="FACET=VALUE",
                    help="extra filter (for tests), e.g. --filter institute=MOHC")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = yaml.safe_load(open(a.config))
    extra = dict(f.split("=", 1) for f in a.filter)
    harvest(cfg, a.project, a.index, a.type, a.out, a.max_slice, extra, a.accept_incomplete)


if __name__ == "__main__":
    main()
