"""Run each attack in its own process inside the code layer and print one JSON line of results.

Started as `python .conduit-attack.py` in the root of a disposable copy, next to .conduit-attack.json.
An attack defines normal() and attack(). Each returns (bool, text): did the feature work, did the attack succeed.
"""
import inspect
import json
from pathlib import Path
import secrets
import subprocess
import sys
import traceback

ROOT = Path(__file__).resolve().parent
TIMEOUT = 20
# How code normally refuses bad input. Any other exception may be a crash, so it never counts as blocked.
REFUSED = (ValueError, PermissionError, FileNotFoundError, subprocess.CalledProcessError)


def watched(function, target):
    """Call function. Also report if a function in the target file ran, so an attack cannot skip the real code."""
    reached = False

    def profile(frame, event, _):
        nonlocal reached
        code = frame.f_code
        # CO_OPTIMIZED marks real functions. Module and class bodies also run on a plain import.
        if event == "call" and code.co_flags & inspect.CO_OPTIMIZED and code.co_filename == target:
            reached = True

    sys.setprofile(profile)
    try:
        result = function()
    finally:
        sys.setprofile(None)
    ok, text = result
    if type(ok) is not bool:
        raise TypeError("expected (bool, text)")
    return ok, str(text)[:300], reached


def refused(error, target):
    """True only when the target file itself turned the input away."""
    return isinstance(error, REFUSED) and any(
        frame.f_code.co_filename == target for frame, _ in traceback.walk_tb(error.__traceback__))


def _raise(_, error):
    raise error


def one(item):
    result = {"normal": "broken", "attack": "unknown", "observed": ""}
    target = str(ROOT / item["file"])
    space = {"__name__": "conduit_attack"}
    try:
        exec(compile(item["code"], "<attack>", "exec"), space)
        ok, text, reached = watched(space["normal"], target)
    except BaseException as error:
        return dict(result, observed=f"Normal use raised {type(error).__name__}: {error}"[:300])
    if not ok or not reached:
        return dict(result, observed=f"Normal use failed: {text}"[:300] if reached
                    else f"Normal use never called {item['file']}")
    result["normal"] = "works"
    if "flask" in sys.modules:  # otherwise a crash becomes a quiet HTTP 500, which looks like a refusal
        sys.modules["flask"].Flask.handle_exception = _raise
    try:
        ok, text, reached = watched(space["attack"], target)
    except BaseException as error:
        if refused(error, target):
            return dict(result, attack="blocked", observed=f"Refused with {type(error).__name__}")
        return dict(result, observed=f"The attack raised {type(error).__name__}: {error}"[:300])
    if ok and not reached:
        return dict(result, observed=f"The attack never called {item['file']}")
    return dict(result, attack="breached" if ok else "blocked", observed=text)


def main():
    items = json.loads((ROOT / ".conduit-attack.json").read_text(encoding="utf-8"))
    results = []
    for index in range(len(items)):
        # shortcut: repository code shares this process and could forge a result, as it could forge a test count.
        marker = secrets.token_hex(16)
        result = {"normal": "broken", "attack": "unknown", "observed": "No result"}
        try:
            done = subprocess.run([sys.executable, __file__, str(index), marker], cwd=ROOT, timeout=TIMEOUT,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            for line in done.stdout.decode(errors="replace").splitlines():
                if line.startswith(marker):
                    result = json.loads(line[len(marker):])
        except subprocess.TimeoutExpired:
            result["observed"] = f"No result after {TIMEOUT} seconds"
        results.append(result)
    print("\n" + json.dumps(results))


if __name__ == "__main__":
    if len(sys.argv) == 3:
        index, marker = int(sys.argv[1]), sys.argv[2]
        sys.argv = sys.argv[:1]
        sys.path[:0] = [str(ROOT), str(ROOT / "src")]
        outcome = one(json.loads((ROOT / ".conduit-attack.json").read_text(encoding="utf-8"))[index])
        print("\n" + marker + json.dumps(outcome), flush=True)
    else:
        main()
