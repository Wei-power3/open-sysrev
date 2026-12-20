# Security policy

## Supported versions

The project is pre-alpha. Only the latest commit on `main` is supported.

## Reporting a vulnerability

Please **do not** open a public issue. Report privately through GitHub's
[private vulnerability reporting](https://github.com/Wei-power3/open-sysrev/security/advisories/new)
for this repository. If that link is unavailable, contact the maintainer through the contact
options on their GitHub profile ([@Wei-power3](https://github.com/Wei-power3)) and ask for a
private channel.

Please include a description, steps to reproduce, affected versions or commits, and the
potential impact. We aim to acknowledge reports within 7 days. This is a volunteer project,
so fix timelines depend on severity and maintainer availability.

## Scope notes

Areas of particular concern once features exist:

- Leakage of API keys or review data (e.g. into logs, caches or exports).
- Prompt injection through retrieved documents that could alter screening, extraction or
  risk-of-bias suggestions.
- Tampering with the audit log.
- Unsafe parsing of untrusted PDF or bibliographic files.
