# Yash · Implementation log

## Required preservation record

Before coding, log the inspected revision, current behavior, reused symbols, uncovered gap and proposed module → production file and symbol. Before handoff, append contract impact, independent test results, reviewer and Pushkar’s coordination record. For any removal or replacement, link the explicit architectural decision, passing regression evidence and rollback procedure. No such change is approved by this planning entry.

## 2026-12-21 · Planning baseline · main b17961c

**Status** — Planning only. No module code, local harness, production changes or module test results. The earlier [audit](../IMPLEMENTATION_AUDIT.md) records a different baseline revision with identical application files.

**Source finding** — Audit A2 shows parseable errors can look empty. A3, A4, A8 and A11 show why omitted rescans, ambient subprocess environments, unsafe paths and source excerpts cannot be trusted. No dedicated inventory, advisory lookup or secret adapter exists. A declared npm package is not evidence of a safe version.

**Proposed decision** — Separate a bounded manifest reader from pure metadata parsers. Run isolated tool adapters behind one injected runner, then normalize evidence and aggregate coverage per root and tool. Keep baseline and rescan rule versions comparable. Treat checked-in deployment configuration as declared intent only. Soham owns runtime observations.

**First pending item** — Y01 · Snapshot reader. A fixture with outside links and oversized files returns a bounded inventory and explicit gaps.

**Pending coordination** — Give Pushkar the scanner and rescan port with stable location fields. Give Soham sanitized declared ports, routes and config references through RepoContext. Give Sukant coverage examples and separate severity and confidence. No module reads another developer’s live workspace.

## Recording future work

Append dated entries with task ID, author, revision, files, contract version, setup changes and rationale. Include expected vs actual results, exact test commands, exit status, redacted evidence location, outstanding blockers and next owner. Label each entry planned, in progress, blocked, locally tested or integration accepted. Preserve superseded decisions and link corrective entries.
