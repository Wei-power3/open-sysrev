"""ClinicalTrials.gov API version 2 (``/api/v2/studies``) with page tokens.

The protocol's query is sent as ``query.term`` (the register's Essie search syntax). Other
API parameters, such as ``query.cond``, ``query.intr`` or ``filter.overallStatus``, go in
the strategy's ``parameters`` and are logged with the query. A register record is a
study, not a publication: deduplication never merges it with a journal article that
cites the same NCT number (see docs/adr/0004-deduplication.md).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from open_sysrev.search.connectors.base import (
    Connector,
    ConnectorError,
    Pager,
    SearchResult,
    reported_total,
)
from open_sysrev.search.http import loggable_params
from open_sysrev.search.records import Record, make_record

ENDPOINT = "https://clinicaltrials.gov/api/v2/studies"


def parse_ctgov(study: dict[str, Any], key: str) -> Record:
    proto = study.get("protocolSection") or {}
    ident = proto.get("identificationModule") or {}
    desc = proto.get("descriptionModule") or {}
    status = proto.get("statusModule") or {}
    sponsor = (proto.get("sponsorCollaboratorsModule") or {}).get("leadSponsor") or {}
    nct = ident.get("nctId")
    secondary = [s.get("id", "") for s in ident.get("secondaryIdInfos") or []]
    start = (status.get("startDateStruct") or {}).get("date") or (
        status.get("studyFirstSubmitDate")
    )
    design = (proto.get("designModule") or {}).get("studyType")
    return make_record(
        key=key,
        source_db="ClinicalTrials.gov",
        raw=study,
        source_record_id=nct,
        title=ident.get("officialTitle") or ident.get("briefTitle"),
        abstract=desc.get("briefSummary"),
        authors=[sponsor["name"]] if sponsor.get("name") else [],
        year=start,
        journal=None,
        trial_ids=[t for t in [nct, *secondary] if t and t.upper().startswith(("NCT", "ISRCTN"))],
        publication_types=["registry record", *([design] if design else [])],
    )


class ClinicalTrialsConnector(Connector):
    name = "clinicaltrials"
    database = "ClinicalTrials.gov"
    interface = "ClinicalTrials.gov API v2"
    min_interval = 1.3
    page_size = 1000

    def search(
        self,
        query: str,
        parameters: Mapping[str, str],
        *,
        key_prefix: str,
        max_records: int | None = None,
    ) -> SearchResult:
        params: dict[str, str] = {
            "format": "json",
            "countTotal": "true",
            "pageSize": str(self.page_size),
            **parameters,
        }
        if query:
            params["query.term"] = query
        records: list[Record] = []
        pages: list[bytes] = []
        notes: list[str] = []
        pager = Pager()
        total: int | None = None
        token: str | None = None
        first = True
        while True:
            request = dict(params, pageToken=token) if token else params
            response = self.client.get(ENDPOINT, request)
            pages.append(response.body)
            data = response.json()
            if not isinstance(data, dict) or "studies" not in data:
                raise ConnectorError("ClinicalTrials.gov response has no 'studies'")
            if first:
                total = reported_total(data.get("totalCount"))
                first = False
            studies = data["studies"]
            room = None if max_records is None else max_records - len(records)
            page = [
                parse_ctgov(study, self._key(key_prefix, len(records) + i))
                for i, study in enumerate(studies[:room] if room is not None else studies)
            ]
            fresh = pager.add_page(page)
            records.extend(page)
            token = data.get("nextPageToken")
            if (
                not studies
                or not fresh
                or not token
                or (max_records is not None and len(records) >= max_records)
                or pager.token_repeated(str(token))
            ):
                break
        return SearchResult(
            records=records,
            reported_total=total,
            complete=pager.complete(len(records), total, notes),
            request=loggable_params(params),
            endpoint=ENDPOINT,
            raw_pages=pages,
            notes=notes,
        )
