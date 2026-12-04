# ESGF metadata harvest: CMIP5 and CORDEX-CMIP5 (release {{version}})

Dataset and file records of CMIP5 and CORDEX-CMIP5 (historical and RCP experiments) as published by the search
services of the Earth System Grid Federation (ESGF), harvested at the dates below, with a ledger of every dataset
version seen and probes of the availability of the files. Built with `esgf-metadata-harvest`
(https://github.com/miguel76/esgf-metadata-harvest, MIT licence); used as the ESGF input of the Climate Change
Knowledge Graph (CCKG, https://w3id.org/climate-change-kg).

ESGF is moving to a new generation of its infrastructure and the index nodes of the old federation are being
switched off: these records preserve what the indices listed (the file records in particular: CMIP5 and most
CORDEX-CMIP5 files have no persistent identifiers) and when.

## Scope

- CMIP5: `project=CMIP5`, `experiment=historical,rcp26,rcp45,rcp60,rcp85`.
- CORDEX-CMIP5: `project=CORDEX`, `experiment=historical,rcp26,rcp45,rcp85`.
- Every record: originals and replicas, latest and superseded versions, retracted ones included.
- Indices: NCI (`https://esgf.nci.org.au/esg-search/search`, old ESGF search API, with copies of the indices of
  CEDA, DKRZ, IPSL, LiU and NOAA) and the US index (`https://esgf-node.ornl.gov/esgf-1-5-bridge`, the
  ESGF-search-compatible bridge of ESGF's new generation; it has no CORDEX-CMIP5).
- The first harvests are the two snapshots taken for the CCKG through the index node of CEDA, which no longer
  answers (CMIP5, 2024-09-18, https://doi.org/10.5281/zenodo.23363413; CORDEX-CMIP5, 2025-05-08,
  https://doi.org/10.5281/zenodo.23477951): latest versions of the originals only, dataset records only.

## Files

All JSON Lines files are gzip-compressed, one JSON object per line, UTF-8.

- `harvest_<date>_<project>_<index>_datasets.jsonl.gz`: the dataset records (`type=Dataset`) as the index returned
  them (all fields).
- `harvest_<date>_<project>_<index>_files.jsonl.gz`: the file records (`type=File`), restricted to `id`,
  `dataset_id` (`<instance_id>|<data_node>` of the dataset), `instance_id`, `master_id`, `title` (file name),
  `version`, `size`, `checksum`, `checksum_type`, `tracking_id`, `url` (`<url>|<mime type>|<service>`: HTTPServer,
  OPENDAP, GridFTP, Globus), `data_node`, `index_node`, `replica`, `latest`, `retracted`, `timestamp`,
  `_timestamp`, `variable`.
- `harvest_..._*.summary.json`: the query, the slices it was split into (each with its count before and after
  paging, the records got, and its timing), and the incomplete slices if any.
- `probes_<date>_<project>.jsonl` and `.summary.json`: for each data node, ten dataset versions drawn at random (seed:
  project and date), one file of each looked up through its index, and the answer to a ranged GET of one byte of its
  HTTPServer URL (status, redirection, error).
- `ledger_<project>.jsonl.gz` and `.summary.json`: one record per dataset version (`instance_id`) seen in any
  harvest: `master_id`, `version`, `metadata` (of its most recent original record), `first_seen`, `last_seen`,
  `seen_in`, `listed_in_last_harvest`, `original_listed_in_last_harvest`, `latest` and `retracted` (as last
  observed), `copies` (per data node: original or replica, first and last seen, indices), `files_in_manifest` (file
  names in the file records), `file_data_nodes`, and all the `observations`.
- `md5sums.txt`.

## Harvests

| Date | Project | Index | Records | Count | Snapshot | Incomplete slices |
|:--|:--|:--|:--|--:|:--|--:|
{{harvests}}

## Availability probes

| Date | Project | Data nodes | Serving (≥ 8 of 10) | Partly serving | Not serving |
|:--|:--|--:|:--|:--|:--|
{{probes}}

## Ledgers

| Project | Dataset versions | Listed at the last harvest | No longer listed | Not latest | Retracted | With file records | Last harvest |
|:--|--:|--:|--:|--:|--:|--:|:--|
{{ledgers}}

## Notes

- A dataset version (`instance_id`) is immutable in ESGF: its records from different indices and dates describe the
  same files; what changes is where and whether it is listed.
- Behaviour of the services at the first harvest: the US index bridge ignores `replica`, keeps only the last value of
  a repeated parameter, accepts no field list and caps `offset` at 9,999; queries were therefore split by facets into
  slices, each checked by count.
- Listed is not downloadable: see the probes. A data node can also serve files no longer listed.

## Sources and credit

The records were published on ESGF (Cinquini et al., 2014) by its data nodes, on behalf of the modelling groups of
CMIP5 (Taylor et al., 2012), coordinated by the Working Group on Coupled Modelling of the World Climate Research
Programme (WCRP), and of CORDEX (Giorgi et al., 2009), WCRP's Coordinated Regional Climate Downscaling Experiment.
They were harvested from the index nodes operated by NCI (Australia) and ORNL (the US index of ESGF), and, for the
first harvests, by CEDA (UK), credited as distributors of the records. The creators of this dataset are those who
harvested and compiled the records.

- Cinquini, L. et al. (2014). The Earth System Grid Federation: An open infrastructure for access to distributed
  geospatial data. Future Generation Computer Systems, 36, 400–417. https://doi.org/10.1016/j.future.2013.07.002
- Taylor, K. E., Stouffer, R. J., & Meehl, G. A. (2012). An overview of CMIP5 and the experiment design. Bulletin of
  the American Meteorological Society, 93(4), 485–498. https://doi.org/10.1175/BAMS-D-11-00094.1
- Giorgi, F., Jones, C., & Asrar, G. R. (2009). Addressing climate information needs at the regional level: the
  CORDEX framework. WMO Bulletin, 58(3), 175–183.

## Licence

CC BY 4.0. The records are metadata published by the ESGF data and index nodes; the data they describe are subject
to the terms of use of CMIP5 and CORDEX.
