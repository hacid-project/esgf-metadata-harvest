# ESGF metadata harvest

Harvests of the dataset and file metadata published on the Earth System Grid Federation (ESGF) for CMIP5,
CORDEX-CMIP5, CMIP6 and CORDEX-CMIP6, kept over time, with a cumulative record of which dataset versions were listed,
where and when. Each release is archived on Zenodo; a release is the input of the
[Climate Change Knowledge Graph](https://w3id.org/climate-change-kg) (CCKG) workflow, which pins one release.

**Status: design (2026-12-04).** Nothing is implemented yet; this README is the proposal to agree on. The analysis
that motivates it (state of the ESGF indices on 2026-12-04, what is left of the CCKG snapshots) is in the paper
repository, `notes/esgf-sources/README.md`.

## Why a separate resource

- ESGF is moving to a new generation of its infrastructure, and the old index nodes are being switched off. The
  search service of CEDA, through which the CCKG snapshots of CMIP5 (2024) and CORDEX-CMIP5 (2025) were taken, is
  gone; 2,352 of the 6,365 CMIP5 datasets of that snapshot are no longer listed as originals, 675 not at all. What
  is not harvested now may not be retrievable later, the file metadata in particular.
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
| US index, ORNL `esgf-node.ornl.gov/esgf-1-5-bridge` | ESGF search compatible, no `fields` | 1,949 | 0 | 14,217,502 | 0 |
| CEDA STAC `api.stac.esgf.ceda.ac.uk` | STAC (items with file assets) | 0 | 0 | 2,216,457 | 32,324 |

Counts: latest versions of the originals of the historical and RCP experiments for CMIP5 and CORDEX-CMIP5, all of
CMIP6 and CORDEX-CMIP6 (CMIP6 historical and ScenarioMIP ssp126, ssp245, ssp370, ssp585 at the US index: 274,776;
CMIP6 historical files at the US index: 9,278,013). The US index and the STAC catalogue partly overlap for CMIP6:
records are reconciled by `instance_id`, a join and not a matching problem. One adapter per API turns records into a
common form; the raw records are kept as well.

## Layout (proposed)

- `config/`: the projects, their queries (facets, experiments) and the indices to harvest each from.
- `workflow/`: Snakemake rules: harvest of the datasets of each project from each index (paged, with retries);
  harvest of the files of the dataset versions not yet in the manifest; availability probes (a few files per data
  node); the ledger; the release (Zenodo).
- `harvests/<date>/` (not in git, published on Zenodo): the records of one harvest, JSON Lines (gzip), one file per
  project and index, plus a summary (queries, counts, failures).
- Release content: the ledger (JSON Lines, one record per dataset version), the file manifest (JSON Lines,
  partitioned by project and first-seen harvest, so that unchanged partitions carry over between Zenodo versions),
  the harvest summaries, the availability probes.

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

**Proposal:** file manifests for CMIP5 and CORDEX-CMIP5 only, harvested once, now, while the old indices answer;
for CMIP6 and CORDEX-CMIP6 the dataset level with the dataset PID (files resolvable through the handles); download
availability measured by probing a few files per data node at each harvest, not per file. To be confirmed.

## Decisions

- **Zenodo**: a new record for this resource (M. Ceriani, 2026-12-04); the two CCKG snapshots are included as its
  first harvests.
- **Licences** (M. Ceriani, 2026-12-04): code under the MIT licence (`LICENSE`); the harvested metadata under
  CC BY 4.0, as the CCKG.

## Open decisions

1. **Scope of CMIP6 and CORDEX-CMIP6 in the harvest** (and, separately, in the KG): all of the projects or the
   experiments of the KG (historical and scenarios). The dataset level is cheap either way; the file manifest is not
   (tens of millions of files for CMIP6).
2. **File manifests**: the proposal above.
3. **Schedule**: manual, or periodic (e.g. monthly with GitHub Actions; a full file harvest is longer than a job).
4. **Default branch** of this repository: the first push is on `claude/relaxed-keller-mlj93j`.
