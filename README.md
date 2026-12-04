# ESGF metadata harvest

Harvests of the dataset and file metadata published on the Earth System Grid Federation (ESGF) for CMIP5,
CORDEX-CMIP5, CMIP6 and CORDEX-CMIP6, kept over time, with a cumulative record of which dataset versions were listed,
where and when. Each release is archived on Zenodo; a release is the input of the
[Climate Change Knowledge Graph](https://w3id.org/climate-change-kg) (CCKG) workflow, which pins one release.

**Status (2026-12-04): first version.** The harvester (dataset and file records, ESGF search API of the old
federation and of the US index), the import of the CCKG snapshots, the availability probes and the ledger are
implemented, with a Snakemake workflow; the first harvest (2026-12-04) is being run. Not yet: the CEDA STAC adapter
(CMIP6, CORDEX-CMIP6), incremental file harvests, the release on Zenodo. The analysis that motivates it (state of the
ESGF indices on 2026-12-04, what is left of the CCKG snapshots) is in the paper repository,
`notes/esgf-sources/README.md`.

## Why a separate resource

- ESGF is moving to a new generation of its infrastructure, and the old index nodes are being switched off. The
  search service of CEDA, through which the CCKG snapshots of CMIP5 (2024) and CORDEX-CMIP5 (2025) were taken, is
  gone, and so are the indices of DKRZ and IPSL. On 2026-12-04 every CMIP5 dataset of that snapshot was still
  listed, but only by putting together two indices (NCI's copy of the old federation, and the US index), 364 of them
  only on data nodes that no longer serve files, and 1,175 CORDEX-CMIP5 datasets were no longer listed. What is not
  harvested now may not be retrievable later, the file metadata in particular.
- A harvest depends on which services are up and takes hours; the CCKG workflow only reads pinned inputs, so that
  the KG can be rebuilt exactly. The harvest is therefore a dataset of its own, with its own releases, and the
  workflow pins one of them as it pins the snapshots now.

## Snapshots and the cumulative record

The ESGF APIs only give the current state. So **each harvest is a snapshot** (what the indices listed on that day),
and **the resource is cumulative by construction**: harvests are never changed or dropped, and every release
rebuilds, from all the harvests so far, a **ledger** of every dataset version ever seen.

This rests on a property of ESGF: a dataset version (`instance_id`, i.e. `master_id` plus version) is immutable. Its
metadata and its list of files do not change; what changes over time is whether and where it is listed (index and
data nodes, originals and replicas), whether it is still the latest version, whether it was retracted, and whether
its files can still be downloaded. Hence:

- the **file list** of a dataset version is harvested once, the first time the version is seen, and kept: the file
  manifest grows incrementally and is never lost when the version leaves the indices;
- each harvest records the **listing state** of all the versions it finds (cheap: one record per dataset);
- the **ledger** gives, per dataset version, its metadata, `first_seen`, `last_seen`, the harvests and indices that
  listed it, its copies (data nodes, original or replica, with first and last seen), `latest` and `retracted` as
  last observed, and the result of the last availability check of its data nodes.

The two CCKG snapshots enter as the first harvests (with their date and their index, CEDA's federated search, and
no file lists), so the ledger starts from what the KG has today.

### What the KG takes

The KG pins **one release** and reads its **ledger**: the merge of all the harvests is done here, once, not in the
KG workflow. The ledger is complete (everything ever seen, including versions no longer listed) and states the
freshness of each record, so the KG can:

- keep every dataset ever published (completeness), each with its listing history (e.g. "listed from 2024-09-18 to
  2026-12-04", or "last seen 2024-09-18"), instead of silently losing the ones that leave the indices;
- describe the latest version of each dataset, the previous ones marked as superseded, as ESGF does;
- leave out, or flag, retracted versions (frequent in CMIP6);
- give the access points of each dataset (data nodes, catalogue or search URL listing its files, PIDs where they
  exist: CMIP6 and CORDEX-CMIP6 have handles for datasets and files, CMIP5 and CORDEX-CMIP5 none) without putting the
  files themselves in the KG.

## Sources (checked 2026-12-04)

| Index | API | CMIP5 | CORDEX-CMIP5 | CMIP6 | CORDEX-CMIP6 |
|:--|:--|--:|--:|--:|--:|
| NCI `esgf.nci.org.au/esg-search/search` (copies of the old federation but LLNL) | ESGF search (Solr JSON), `fields`, offset paging | 3,531 | 145,297 | | |
| LiU `esg-dn1.nsc.liu.se/esg-search/search` | same | | 145,297 | | |
| US index, ORNL `esgf-node.ornl.gov/esgf-1-5-bridge` | ESGF search compatible, no `fields` (see below) | 3,444 | 0 | 14,217,502 | 0 |
| CEDA STAC `api.stac.esgf.ceda.ac.uk` | STAC (items with file assets) | 0 | 0 | 2,216,457 | 32,324 |

Counts: latest versions of the originals of the historical and RCP experiments for CMIP5 and CORDEX-CMIP5, all of
CMIP6 and CORDEX-CMIP6 (CMIP6 historical and ScenarioMIP ssp126, ssp245, ssp370, ssp585 at the US index: 274,776;
CMIP6 historical files at the US index: 9,278,013). The US index and the STAC catalogue partly overlap for CMIP6:
records are reconciled by `instance_id`, a join and not a matching problem. One adapter per API turns records into a
common form; the raw records are kept as well.

## Behaviour of the services (observed 2026-12-04)

| | Old API (NCI, LiU) | US index bridge (ORNL) |
|:--|:--|:--|
| Field list | `fields=` (`fl=` rejected) | none accepted (`fields`, `fl`: "extra_forbidden"); full records |
| `replica` filter | applied | **ignored** (both kinds returned; the `replica` field of each record is right) |
| Multiple values | comma list, or repeated parameter | comma list only: **a repeated parameter keeps its last value** |
| Paging | `offset`, `limit` ≤ 10,000; no `sort` | **`offset` ≤ 9,999**, `limit` ≤ 10,000; rate limited (HTTP 429 from Globus Search) |

Hence: filters are always sent as comma lists; each query is split by facets into slices small enough to page with
low offsets (≤ 50,000 records at NCI, ≤ 10,000 at the bridge), a facet being used only if its counts add up to the
total; each slice is counted before and after paging and retried if the records got do not match; requests to the
bridge are spaced (2 s) and retried with a long backoff on 429.

## Layout

- `config/config.yaml`: the indices (URL, capabilities, slice size, workers), the projects (query, indices, facets
  to split by, whether to harvest files), the fields kept for file records, the CCKG snapshots, the probes.
- `harvester/`: `esgsearch.py` (client and slicing), `harvest.py` (one project, one index, datasets or files),
  `snapshots.py` (import of a CCKG snapshot), `probes.py`, `ledger.py`. Each is a command (`python -m harvester.X
  --help`).
- `workflow/Snakefile`: `snakemake -s workflow/Snakefile --config date=YYYY-MM-DD --cores 4` (targets `all`,
  `datasets`, `files`, `snapshots`, `ledgers`). Needs Python ≥ 3.10 with `requests`, `pyyaml`, `snakemake`.
- `harvests/<date>/<project>/<index>/{datasets,files}/` (not in git, to be published on Zenodo):
  `records.jsonl.gz` (the records as the index returned them; file records restricted to `file_fields`),
  `summary.json` (query, slices with their counts, timings and completeness), `plan.json` and `parts/` (the slices,
  for resuming). The snapshots are `harvests/2024-09-18/cmip5/ceda/` and `harvests/2025-05-08/cordex-cmip5/ceda/`.
- `probes/<date>/<project>.jsonl` and `.summary.json`: the availability probes (10 files per data node, from
  distinct dataset versions drawn with a seed from the project and the date).
- `ledger/<project>.jsonl.gz` and `.summary.json`: one record per dataset version (`instance_id`): `master_id`,
  `version`, `metadata` (of its most recent original record), `first_seen`, `last_seen`, `seen_in`,
  `listed_in_last_harvest`, `original_listed_in_last_harvest`, `latest` and `retracted` (as last observed),
  `copies` (per data node: original or replica, first and last seen, indices), `files_in_manifest`,
  `file_data_nodes`, and all the `observations` (harvest, index, data node, replica, latest, retracted, size, number
  of files).
- Release content (to do): the ledgers, the file manifests (partitioned by project and first-seen harvest, so that
  unchanged partitions carry over between Zenodo versions), the harvest summaries, the probes.

## File manifests: what they are for, and their cost (2026-12-04)

The value of a file list is not its download URLs, which rot (hosts move, e.g. IPSL; nodes stop serving, e.g. DKRZ
for CMIP5, CINECA), but the **identity of the files**: name, size, checksum and tracking id tell which files make a
dataset version, wherever a copy is (another data node, the CEDA archive, an institutional mirror, a user's disk).

- An index and a data node are separate services: a dataset can leave the index while its node still serves it
  (the Thai CORDEX node, 1,176 datasets delisted, still serves files; the CMIP5 nodes indexed by LLNL, DIAS, NASA,
  CCCma, still serve), and a listed dataset can be on a node that no longer serves. Without the file names there is
  not even a URL to try.
- **CMIP5 and most of CORDEX-CMIP5 have no PIDs**: their tracking ids are bare UUIDs (a few recent CORDEX-CMIP5 files
  have handles, `hdl:21.14103/...`, 268 of a sample of 10,000), so once the old indices go, the manifest is the only
  public record of their files. **CMIP6 and CORDEX-CMIP6 have handles** for datasets and files (`hdl:21.14100/...`),
  whose records (name, size, checksum, URLs, and the unpublication of the file) persist in the Handle System: a
  manifest would repeat them.
- **Cost, measured**: 10,000 file records per request in about 7 s from NCI, about 84 bytes per file compressed. The
  7.3 million files of the CMIP5 and CORDEX-CMIP5 datasets: a few hours (split by facets to keep the offsets low),
  about 600 MB, once (versions are immutable). Not in the KG.

**Decided** (M. Ceriani, 2026-12-04): file manifests for CMIP5 and CORDEX-CMIP5 only, harvested once, now, while
the old indices answer (originals and replicas, all versions: 8.9 million records, see below); for CMIP6 and
CORDEX-CMIP6 the dataset level with the dataset PID (files resolvable through the handles); download availability
measured by probing a few files per data node at each harvest, not per file.

## First harvest (2026-12-04)

Scope: the experiments of the CCKG (CMIP5: historical, rcp26, rcp45, rcp60, rcp85; CORDEX: historical, rcp26,
rcp45, rcp85), all records (originals and replicas, all versions).

| Harvest | Index | Datasets | Files |
|:--|:--|--:|--:|
| CMIP5 | NCI | 14,971 | 1,920,321 (running) |
| CMIP5 | US index | 12,509 | 1,679,513 (running) |
| CORDEX-CMIP5 | NCI | 151,884 | 5,305,476 (to run) |

Ledgers (with the snapshots): CMIP5 10,707 dataset versions (6,445 from the snapshot, all still listed with their
originals; 4,262 first seen, among which the latest versions, listed only as replicas, of 1,318 datasets not in the
snapshot); CORDEX-CMIP5 152,781 (1,175 of the snapshot no longer listed; 7,288 first seen). Probes: CMIP5, 9 of 15
data nodes serving (8 or more of 10 files), CORDEX-CMIP5, 6 of 14.

## Decisions

- **Zenodo**: a new record for this resource (M. Ceriani, 2026-12-04); the two CCKG snapshots are included as its
  first harvests.
- **Licences** (M. Ceriani, 2026-12-04): code under the MIT licence (`LICENSE`); the harvested metadata under
  CC BY 4.0, as the CCKG.

## Open decisions

1. **Scope of CMIP6 and CORDEX-CMIP6 in the harvest** (and, separately, in the KG): all of the projects or the
   experiments of the KG (historical and scenarios). The dataset level is cheap either way; the file manifest is not
   (tens of millions of files for CMIP6).
2. **Schedule**: manual, or periodic (e.g. monthly with GitHub Actions; a full file harvest is longer than a job).
3. **Default branch** of this repository: the first push is on `claude/relaxed-keller-mlj93j`.
4. **Where the harvests are kept until the Zenodo release**: they are not in git (about 1 GB with the file
   records), and the machine of the first harvest is temporary.
