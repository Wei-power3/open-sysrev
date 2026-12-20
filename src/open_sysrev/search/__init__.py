"""Search stage (Phase 2): connectors, file import, search log, PRISMA-S, PRESS, dedup.

* :mod:`~open_sysrev.search.connectors`: PubMed, Europe PMC, OpenAlex, Semantic Scholar,
  Crossref and ClinicalTrials.gov behind one interface.
* :mod:`~open_sysrev.search.imports`: RIS, MEDLINE/NBIB and CSV/TSV exports from other
  databases.
* :mod:`~open_sysrev.search.log`: running and importing searches against the locked
  protocol; the search log read back from the audit log.
* :mod:`~open_sysrev.search.prisma_s`, :mod:`~open_sysrev.search.press`,
  :mod:`~open_sysrev.search.syntax`: reporting and peer-review aids.
* :mod:`~open_sysrev.search.dedup`, :mod:`~open_sysrev.search.dedup_log`: deduplication.
"""

from open_sysrev.search.records import Record, make_record

__all__ = ["Record", "make_record"]
