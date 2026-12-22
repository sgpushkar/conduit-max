# Yash · Repository analysis and security scanning

Provides repository inventory, static analysis normalization, and rescan comparison modules in `repository_analysis/`.

## What exists

- `repository_analysis/`: Bounded snapshot reader (`snapshot.py`), repository context inventory and static route extraction (`inventory.py`, `routes.py`), Semgrep validation and compatibility (`semgrep_adapter.py`, `compatibility.py`), offline dependency/secret/config adapters (`dependencies.py`, `secrets_adapter.py`, `config_checks.py`), normalization and coverage (`normalize.py`, `coverage.py`), rescan comparison (`rescan.py`), adapter ports (`adapter.py`), and CLI demo (`demo.py`).
- `orchestr/app/services/team.py` integrates `repository_analysis/adapter.py::run_inventory`.
- Dependency advisory (`dependencies.py`), secret/config checks (`secrets_adapter.py`, `config_checks.py`), Semgrep record validation (`semgrep_adapter.py`), normalization (`normalize.py`), and normalized rescan (`rescan.py`) are tested in `yash/tests/` but not yet connected to `orchestr/app/`.
- `fixtures/`, `tests/` (`test_y01.py` through `test_y10.py`), and `requirements-dev.txt`.

## Documents

- [Integration guide](INTEGRATION_GUIDE.md)
