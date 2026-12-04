"""Client of the ESGF search API (the Solr-based `esg-search` of the old federation, and the compatible
"1.5 bridge" of the US index at ORNL), with facet-split slicing so that offsets stay low.

Behaviour of the services, observed on 2026-12-04 (see README.md):
- old API (NCI, LiU): `fields=` restricts the fields (`fl=` is rejected); multi-valued filters as comma lists;
  `sort` is rejected, so paging relies on the (stable) default order and every slice is checked by count;
- ORNL bridge: rejects both `fields` and `fl`; ignores `replica`; a repeated parameter keeps only its last value,
  so multi-valued filters must be comma lists (as here); `offset` must be <= 9999; rate limited (HTTP 429);
- NCI, now and then on heavy pages: an answer from a search that was not distributed (no `shards` among the echoed
  parameters, `numFound` 0, no records). Answers without `shards` are therefore rejected and retried, and every page
  must report the count of its slice.
"""

from __future__ import annotations

import json
import logging
import random
import threading
import time
import urllib.parse
from dataclasses import dataclass, field

import requests

log = logging.getLogger(__name__)

FORMAT = "application/solr+json"
USER_AGENT = "esgf-metadata-harvest/0.1 (+https://github.com/hacid-project/esgf-metadata-harvest)"


class SearchError(RuntimeError):
    pass


class NotDistributed(SearchError):
    """An answer of a search that was not distributed over the shards (seen at NCI on heavy pages)."""


@dataclass
class Index:
    name: str
    url: str
    supports_fields: bool = True
    supports_replica_filter: bool = True
    max_limit: int = 10000
    timeout: int = 600
    retries: int = 7
    min_interval: float = 0.0  # seconds between the starts of two requests (rate limit)
    require_shards: bool = True  # reject answers of a search that was not distributed
    session: requests.Session = field(default_factory=requests.Session, repr=False)

    def __post_init__(self):
        self.session.headers["User-Agent"] = USER_AGENT
        self._lock = threading.Lock()
        self._next = 0.0

    def _wait_turn(self):
        with self._lock:
            t = time.monotonic()
            start = max(t, self._next)
            self._next = start + self.min_interval
        if start > t:
            time.sleep(start - t)

    # -- low level -----------------------------------------------------------------------------------------
    def build_url(self, params: dict) -> str:
        items = []
        for k, v in params.items():
            if v is None:
                continue
            if isinstance(v, (list, tuple)):
                v = ",".join(str(x) for x in v)
            elif isinstance(v, bool):
                v = "true" if v else "false"
            items.append((k, str(v)))
        items.append(("format", FORMAT))
        return self.url + "?" + urllib.parse.urlencode(items)

    def get(self, params: dict) -> dict:
        url = self.build_url(params)
        delay = 5.0
        last = None
        for attempt in range(1, self.retries + 1):
            self._wait_turn()
            try:
                r = self.session.get(url, timeout=self.timeout)
                if r.status_code == 200:
                    data = r.json()
                    if "response" not in data:
                        last = f"no response in JSON: {str(data)[:200]}"
                    elif self.require_shards and not data.get("responseHeader", {}).get("params", {}).get("shards"):
                        last = f"search not distributed (no shards), numFound {data['response'].get('numFound')}"
                        if attempt >= 2 and params.get("limit", 0):
                            raise NotDistributed(f"{url}: {last}")  # the caller asks for a smaller page
                    else:
                        return data
                else:
                    last = f"HTTP {r.status_code}: {r.text[:200]}"
                    if r.status_code in (400, 404, 422):
                        raise SearchError(f"{url}: {last}")
            except (requests.RequestException, json.JSONDecodeError) as e:
                last = f"{type(e).__name__}: {e}"
            log.warning("%s attempt %d/%d failed: %s", self.name, attempt, self.retries, last)
            if attempt < self.retries:
                if last.startswith("HTTP 429"):  # rate limited (the US index answers from Globus Search)
                    delay = max(delay, 60.0)
                time.sleep(delay * (1 + random.random() / 2))
                delay = min(delay * 3, 600)
        raise SearchError(f"{url}: {last}")

    # -- queries -------------------------------------------------------------------------------------------
    def filters(self, query: dict) -> dict:
        q = dict(query)
        if not self.supports_replica_filter:
            q.pop("replica", None)
        return q

    def count(self, query: dict) -> int:
        return self.get({**self.filters(query), "limit": 0})["response"]["numFound"]

    def facet_counts(self, query: dict, facet: str) -> tuple[int, list[tuple[str, int]]]:
        d = self.get({**self.filters(query), "limit": 0, "facets": facet})
        flat = d.get("facet_counts", {}).get("facet_fields", {}).get(facet, [])
        return d["response"]["numFound"], [(flat[i], flat[i + 1]) for i in range(0, len(flat), 2)]

    def page(self, query: dict, offset: int, limit: int, fields: list[str] | None = None) -> dict:
        p = {**self.filters(query), "offset": offset, "limit": limit}
        if fields and self.supports_fields:
            p["fields"] = fields
        return self.get(p)


# -- slicing ---------------------------------------------------------------------------------------------------

def plan_slices(index: Index, query: dict, split_facets: list[str], max_slice: int,
                _n: int | None = None) -> list[tuple[dict, int]]:
    """Partition `query` into sub-queries of at most `max_slice` records, adding one single-valued facet filter at a
    time. A facet is used only if its counts add up exactly to the total (single-valued, no record without it);
    otherwise the next one is tried. A slice that no facet can split is returned as it is (paged deep)."""
    n = index.count(query) if _n is None else _n
    if n <= max_slice:
        return [(query, n)]
    for f in split_facets:
        total, counts = index.facet_counts(query, f)
        values = [(v, c) for v, c in counts if c > 0]
        if len(values) < 2 or sum(c for _, c in values) != total or any("," in v for v, _ in values):
            continue
        rest = [x for x in split_facets if x != f]
        out = []
        for v, c in values:
            sub = {**query, f: v}
            out += [(sub, c)] if c <= max_slice else plan_slices(index, sub, rest, max_slice, c)
        return out
    log.warning("%s: cannot split %s (%d records); paging it whole", index.name, query, n)
    return [(query, n)]


MIN_LIMIT = 500


def get_page(index: Index, query: dict, offset: int, fields, expected: int, limit: int,
             tries: int = 5) -> tuple[dict, int]:
    """A page whose `numFound` is the count of the slice and which is not empty (retried otherwise), and the page
    size used: halved, down to MIN_LIMIT, while the index answers without distributing the search."""
    for t in range(1, tries + 1):
        try:
            d = index.page(query, offset, limit, fields)
        except NotDistributed:
            if limit <= MIN_LIMIT:
                raise
            limit = max(MIN_LIMIT, limit // 2)
            log.warning("%s: page at %d of %s not distributed; page size now %d", index.name, offset, query, limit)
            continue
        if d["response"]["numFound"] == expected and d["response"]["docs"]:
            return d, limit
        log.warning("%s: page at %d of %s: numFound %d (expected %d), %d records; retry %d/%d", index.name, offset,
                    query, d["response"]["numFound"], expected, len(d["response"]["docs"]), t, tries)
        time.sleep(10 * t)
    return d, limit


def fetch_slice(index: Index, query: dict, fields: list[str] | None = None, project=None, attempts: int = 3):
    """All the records of a slice, deduplicated by `id`, with a report. The count is taken before and after
    paging; the slice is retried if the records got do not match it."""
    for attempt in range(1, attempts + 1):
        n0 = index.count(query)
        docs, seen, dup, pages = [], set(), 0, 0
        offset, limit = 0, index.max_limit
        while offset < n0:
            d, limit = get_page(index, query, offset, fields, n0, limit)
            pages += 1
            batch = d["response"]["docs"]
            if not batch:
                break
            for doc in batch:
                if project:
                    doc = project(doc)
                if doc["id"] in seen:
                    dup += 1
                    continue
                seen.add(doc["id"])
                docs.append(doc)
            offset += len(batch)
        n1 = index.count(query)
        ok = len(docs) == n0 == n1
        report = {"query": query, "count_before": n0, "count_after": n1, "records": len(docs), "page_size": limit,
                  "duplicates": dup, "pages": pages, "complete": ok, "attempts": attempt}
        if ok:
            break
        log.warning("%s: slice %s incomplete (%d records, count %d/%d)", index.name, query, len(docs), n0, n1)
    return docs, report
