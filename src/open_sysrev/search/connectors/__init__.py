"""Connectors for databases and registers with public APIs."""

from __future__ import annotations

from open_sysrev.search.connectors.base import Connector, ConnectorError, SearchResult
from open_sysrev.search.connectors.clinicaltrials import ClinicalTrialsConnector
from open_sysrev.search.connectors.crossref import CrossrefConnector
from open_sysrev.search.connectors.europepmc import EuropePMCConnector
from open_sysrev.search.connectors.openalex import OpenAlexConnector
from open_sysrev.search.connectors.pubmed import PubMedConnector
from open_sysrev.search.connectors.semanticscholar import SemanticScholarConnector

CONNECTORS: dict[str, type[Connector]] = {
    c.name: c
    for c in (
        PubMedConnector,
        EuropePMCConnector,
        OpenAlexConnector,
        SemanticScholarConnector,
        CrossrefConnector,
        ClinicalTrialsConnector,
    )
}

__all__ = ["CONNECTORS", "Connector", "ConnectorError", "SearchResult"]
