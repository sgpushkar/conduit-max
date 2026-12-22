"""C1 inventory only. No target, scanner or delivery work."""
import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .snapshot import Budget, Request, Scope, Snapshot, inventory


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=["C1"], required=True)
    parser.parse_args()
    now = datetime(2026, 12, 21, tzinfo=timezone.utc)
    end = now + timedelta(minutes=1)
    scope = Scope(run_id="run-a", request_id="request-a", actor_id="actor-a",
                  repo_id="repo-a", base_sha="fixture-a")
    request = Request(schema_version="1.0.0", scope=scope, deadline_at=end,
                      cancellation_requested=False)
    snapshot = Snapshot(scope=scope, root=Path(__file__).absolute().parents[1] / "fixtures" / "repository_analysis",
                        approved_paths=("tree.json",), allowed=True, expires_at=end,
                        budget=Budget(max_files=1, max_file_bytes=4096,
                                      max_total_bytes=4096, max_depth=0))
    print(inventory(request, snapshot, now=lambda: now).model_dump_json(exclude_none=True))


if __name__ == "__main__":
    main()
