"""Harvest the dataset or file records of one project from one index into
`<out>/records.jsonl.gz` plus `<out>/summary.json`, `<out>` being `<root>/<date>/<project>/<index>/<kind>`.

Resumable: each slice is written to `<out>/parts/` when complete, and skipped on a rerun.

    python -m harvester.harvest --config config/config.yaml --project cmip5 --index nci --type Dataset \
        --out harvests/2026-12-04/cmip5/nci/datasets

File records, two modes (`--mode auto`, the default, takes `incremental` if the project has file records from an
earlier date under `<root>`, `full` otherwise):
- `full`: every file record of the project's query, in slices split by facets;
- `incremental`: only the files of the dataset copies (`dataset_id`, i.e. `<instance_id>|<data_node>`) listed in the
  dataset harvest of the same date and index and absent from every earlier file harvest of the project (a dataset
  version is immutable, so its files are harvested once per copy), queried as lists of `dataset_id`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import glob
import gzip
import hashlib
import json
import logging
import os
import shutil
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

import yaml

from . import FORMAT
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


def layout(out: str) -> tuple[str, str]:
    """(root, date) of a harvest directory `<root>/<date>/<project>/<index>/<kind>`."""
    parts = os.path.normpath(out).split(os.sep)
    if len(parts) < 5:
        raise SystemExit(f"--out must be <root>/<date>/<project>/<index>/<kind>: {out}")
    return os.sep.join(parts[:-4]) or ".", parts[-4]


def earlier_file_harvests(root: str, project: str, date: str) -> list[str]:
    return sorted(p for p in glob.glob(os.path.join(root, "*", project, "*", "files", "records.jsonl.gz"))
                  if p.split(os.sep)[-5] < date)


def plan_incremental(index: Index, root: str, project: str, index_name: str, date: str, max_slice: int,
                     url_budget: int = 6000) -> dict:
    """Batches of the dataset copies not yet in the file records: each batch is one query with a comma list of
    `dataset_id` (URL at most `url_budget` characters of ids: NCI answers 414 at about 9,000) and at most `max_slice`
    files by the `number_of_files` of the dataset records (a dataset has at most about 8,000 files)."""
    earlier = earlier_file_harvests(root, project, date)
    known = set()
    for p in earlier:
        log.info("reading the dataset ids of %s", p)
        with gzip.open(p, "rt", encoding="utf-8") as f:
            for line in f:
                known.add(json.loads(line)["dataset_id"])
    current = {}
    with gzip.open(os.path.join(root, date, project, index_name, "datasets", "records.jsonl.gz"), "rt",
                   encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            current[r["id"]] = r.get("number_of_files") or 0
    new = sorted(i for i in current if i not in known)
    batches, batch, length, files = [], [], 0, 0
    for i in new:
        n = len(urllib.parse.quote(i)) + 3
        if batch and (length + n > url_budget or files + current[i] > max_slice):
            batches.append((batch, files))
            batch, length, files = [], 0, 0
        batch.append(i)
        length += n
        files += current[i]
    if batch:
        batches.append((batch, files))
    log.info("%s %s: %d dataset copies listed, %d already with file records, %d to query in %d batches",
             project, index_name, len(current), len(current) - len(new), len(new), len(batches))
    slices = [{"query": {"type": "File", "dataset_id": b}, "count": n, "key": slice_key({"type": "File", "dataset_id": b})}
              for b, n in batches]
    return {"mode": "incremental", "query": {"type": "File", "dataset_id": "dataset copies of the dataset harvest"
                                             " of the same date and index, not in earlier file harvests"},
            "earlier_file_harvests": earlier, "datasets_listed": len(current),
            "datasets_with_file_records": len(current) - len(new), "datasets_queried": len(new),
            "total": sum(n for _, n in batches), "planned": now(), "slices": slices}


def harvest(cfg: dict, project: str, index_name: str, rtype: str, out: str, max_slice: int | None = None,
            extra: dict | None = None, accept_incomplete: bool = False, mode: str = "auto") -> dict:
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
    root, date = layout(out)
    if os.path.exists(plan_file):
        plan = json.load(open(plan_file))
    else:
        if rtype == "File" and mode == "auto":
            mode = "incremental" if earlier_file_harvests(root, project, date) else "full"
        if rtype == "File" and mode == "incremental":
            if extra:
                raise SystemExit("--filter is not supported with --mode incremental")
            plan = plan_incremental(index, root, project, index_name, date, max_slice)
        else:
            total = index.count(query)
            log.info("%s %s %s: %d records; planning slices of <= %d", project, index_name, rtype, total, max_slice)
            plan = {"mode": "full", "query": query, "total": total, "planned": now(),
                    "slices": [{"query": q, "count": n, "key": slice_key(q)}
                               for q, n in plan_slices(index, query, pcfg["split"][rtype], max_slice, total)]}
        json.dump(plan, open(plan_file + ".tmp", "w"), indent=1)
        os.replace(plan_file + ".tmp", plan_file)
    query = plan["query"]
    log.info("%s: %d slices", plan.get("mode", "full"), len(plan["slices"]))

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
        "format": FORMAT, "date": date, "mode": plan.get("mode", "full"),
        "project": project, "index": index_name, "index_url": index.url, "type": rtype, "query": query,
        **{k: plan[k] for k in ("earlier_file_harvests", "datasets_listed", "datasets_with_file_records",
                                "datasets_queried") if k in plan},
        "fields": fields if index.supports_fields else None,
        "projected_fields": fields if (fields and not index.supports_fields) else None,
        "planned": plan["planned"], "total_at_planning": plan["total"], "started": started, "finished": now(),
        "slices": len(rs), "records": sum(r["records"] for r in rs),
        "incomplete_slices": [r for r in rs if not r["complete"]],
        "slice_reports": rs,
    }
    json.dump(summary, open(os.path.join(out, "summary.json"), "w"), indent=1)
    log.info("%s %s %s: %d records (%d expected at planning), %d incomplete slices", project, index_name, rtype,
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
    ap.add_argument("--mode", choices=["auto", "full", "incremental"], default="auto",
                    help="for file records (see above); fixed by the first run in <out>/plan.json")
    ap.add_argument("--filter", action="append", default=[], metavar="FACET=VALUE",
                    help="extra filter (for tests), e.g. --filter institute=MOHC")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = yaml.safe_load(open(a.config))
    extra = dict(f.split("=", 1) for f in a.filter)
    harvest(cfg, a.project, a.index, a.type, a.out, a.max_slice, extra, a.accept_incomplete, a.mode)


if __name__ == "__main__":
    main()
