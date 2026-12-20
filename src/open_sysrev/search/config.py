"""User configuration for the search connectors: contact e-mail and API keys.

Nothing here is hard-coded and nothing here is stored in the review folder, because a
review folder is meant to be shared. Values come from, in order of precedence:

1. environment variables (``SYSREV_CONTACT_EMAIL``, ``SYSREV_NCBI_TOOL``,
   ``SYSREV_NCBI_EMAIL``, ``SYSREV_NCBI_API_KEY``, ``SYSREV_OPENALEX_API_KEY``,
   ``SYSREV_S2_API_KEY``);
2. a YAML file at ``$SYSREV_CONFIG``, or else ``~/.config/open-sysrev/config.yaml``::

       contact_email: you@example.org      # sent to OpenAlex, Crossref (polite pools)
       ncbi:
         tool: my-review-tool               # NCBI asks for 'tool' and 'email'
         email: you@example.org
         api_key: ...                       # optional; raises the PubMed rate limit
       openalex:
         api_key: ...                       # optional
       semantic_scholar:
         api_key: ...                       # optional; recommended

The audit log records only *whether* a key or e-mail was configured, never its value.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONFIG = Path("~/.config/open-sysrev/config.yaml")


class SearchConfigError(Exception):
    pass


@dataclass(frozen=True)
class SearchConfig:
    contact_email: str | None = None
    ncbi_tool: str | None = None
    ncbi_email: str | None = None
    ncbi_api_key: str | None = None
    openalex_api_key: str | None = None
    s2_api_key: str | None = None

    def describe(self) -> dict[str, bool]:
        """What was configured, for the audit log (no values)."""
        return {
            "contact_email": bool(self.contact_email),
            "ncbi_tool": bool(self.ncbi_tool),
            "ncbi_email": bool(self.ncbi_email),
            "ncbi_api_key": bool(self.ncbi_api_key),
            "openalex_api_key": bool(self.openalex_api_key),
            "s2_api_key": bool(self.s2_api_key),
        }


def _section(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name) or {}
    if not isinstance(value, dict):
        raise SearchConfigError(f"config: '{name}' must be a mapping")
    return value


def load_search_config(env: dict[str, str] | None = None, path: Path | None = None) -> SearchConfig:
    env = dict(os.environ) if env is None else env
    if path is None:
        path = Path(env.get("SYSREV_CONFIG") or DEFAULT_CONFIG).expanduser()
    data: dict[str, Any] = {}
    if path.exists():
        try:
            loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise SearchConfigError(f"{path}: not valid YAML ({exc})") from exc
        if loaded is not None and not isinstance(loaded, dict):
            raise SearchConfigError(f"{path}: expected a mapping at the top level")
        data = loaded or {}
    ncbi = _section(data, "ncbi")

    def pick(env_name: str, value: Any) -> str | None:
        chosen = env.get(env_name) or value
        return str(chosen).strip() or None if chosen else None

    return SearchConfig(
        contact_email=pick("SYSREV_CONTACT_EMAIL", data.get("contact_email")),
        ncbi_tool=pick("SYSREV_NCBI_TOOL", ncbi.get("tool")),
        ncbi_email=pick("SYSREV_NCBI_EMAIL", ncbi.get("email") or data.get("contact_email")),
        ncbi_api_key=pick("SYSREV_NCBI_API_KEY", ncbi.get("api_key")),
        openalex_api_key=pick("SYSREV_OPENALEX_API_KEY", _section(data, "openalex").get("api_key")),
        s2_api_key=pick("SYSREV_S2_API_KEY", _section(data, "semantic_scholar").get("api_key")),
    )
