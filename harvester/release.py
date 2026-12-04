"""Assemble a release: the files to deposit on Zenodo, flat (Zenodo has no folders), with a README and checksums.

    python -m harvester.release --version 2026-12-04 --out release/2026-12-04

Contents: every harvest found under harvests/ (records and summary of each, the CCKG snapshots included), the probes,
the ledgers. Files are named after the harvest they come from, so that a later release, as a new version of the same
Zenodo record, keeps the files of the earlier harvests unchanged and adds the new ones.
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import shutil

from . import FORMAT, RELEASE_VERSION

HERE = os.path.dirname(os.path.abspath(__file__))


def link_or_copy(src: str, dst: str):
    if os.path.exists(dst):
        os.remove(dst)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def md5(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fmt(n):
    return f"{n:,}" if isinstance(n, int) else ("" if n is None else str(n))


def build(version: str, out: str, harvests="harvests", probes="probes", ledger="ledger") -> list[str]:
    if not RELEASE_VERSION.match(version):
        raise SystemExit(f"release version {version!r}: expected YYYY-MM-DD (date of the last harvest), or "
                         "YYYY-MM-DD.N for a re-release of the same date")
    last = max(d for d in os.listdir(harvests) if re.match(r"^\d{4}-\d{2}-\d{2}$", d))
    if version.split(".")[0] != last:
        raise SystemExit(f"release version {version}: the last harvest is of {last}")
    os.makedirs(out, exist_ok=True)
    files, rows = [], []
    for s in sorted(glob.glob(os.path.join(harvests, "*", "*", "*", "*", "summary.json"))):
        d = os.path.dirname(s)
        date, project, index, kind = d.split(os.sep)[-4:]
        summ = json.load(open(s))
        base = f"harvest_{date}_{project}_{index}_{kind}"
        for src, suffix in ((os.path.join(d, "records.jsonl.gz"), ".jsonl.gz"), (s, ".summary.json")):
            link_or_copy(src, os.path.join(out, base + suffix))
            files.append(base + suffix)
        rows.append((date, project, index, kind, summ.get("records"), "snapshot" if summ.get("snapshot") else "",
                     len(summ.get("incomplete_slices", []))))
    probe_rows = []
    for s in sorted(glob.glob(os.path.join(probes, "*", "*.summary.json"))):
        date = s.split(os.sep)[-2]
        project = os.path.basename(s)[: -len(".summary.json")]
        for src, suffix in ((s[: -len(".summary.json")] + ".jsonl", ".jsonl"), (s, ".summary.json")):
            link_or_copy(src, os.path.join(out, f"probes_{date}_{project}{suffix}"))
            files.append(f"probes_{date}_{project}{suffix}")
        p = json.load(open(s))
        probe_rows.append((date, project, len(p["data_nodes"]), ", ".join(p["serving_nodes"]) or "none",
                           ", ".join(p.get("partly_serving_nodes", [])) or "none", ", ".join(p["not_serving_nodes"]) or "none"))
    ledger_rows = []
    for s in sorted(glob.glob(os.path.join(ledger, "*.summary.json"))):
        project = os.path.basename(s)[: -len(".summary.json")]
        for src, suffix in ((s[: -len(".summary.json")] + ".jsonl.gz", ".jsonl.gz"), (s, ".summary.json")):
            link_or_copy(src, os.path.join(out, f"ledger_{project}{suffix}"))
            files.append(f"ledger_{project}{suffix}")
        L = json.load(open(s))
        ledger_rows.append((project, L["versions"], L["listed_in_last_harvest"], L["versions"] - L["listed_in_last_harvest"],
                            L["not_latest"], L["retracted"], L["with_files_in_manifest"], L["last_harvest"]))

    template = open(os.path.join(HERE, "release_readme.md")).read()
    t_h = "\n".join(f"| {d} | {p} | {i} | {k} | {fmt(n)} | {sn} | {inc} |" for d, p, i, k, n, sn, inc in rows)
    t_p = "\n".join(f"| {d} | {p} | {n} | {s} | {ps} | {ns} |" for d, p, n, s, ps, ns in probe_rows)
    t_l = "\n".join("| " + " | ".join(fmt(x) for x in r) + " |" for r in ledger_rows)
    readme = (template.replace("{{version}}", version).replace("{{format}}", str(FORMAT)).replace("{{harvests}}", t_h)
              .replace("{{probes}}", t_p).replace("{{ledgers}}", t_l))
    open(os.path.join(out, "README.md"), "w").write(readme)
    files.insert(0, "README.md")
    with open(os.path.join(out, "md5sums.txt"), "w") as w:
        for f in files:
            w.write(f"{md5(os.path.join(out, f))}  {f}\n")
    files.append("md5sums.txt")
    # files of an earlier assembly no longer produced
    for f in os.listdir(out):
        if f not in files:
            os.remove(os.path.join(out, f))
    with open(os.path.join(out, "FILES"), "w") as w:
        w.write("\n".join(files) + "\n")
    return files


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", required=True,
                    help="YYYY-MM-DD, the date of the last harvest; YYYY-MM-DD.N for a re-release of that date")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    for f in build(a.version, a.out):
        print(f)


if __name__ == "__main__":
    main()
