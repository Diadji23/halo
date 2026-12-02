"""Run ``modal run <script>`` (default ``toolinj/modal/eval_modal.py``) under a watchdog, then print the month's Modal bill.

The watchdog stops the app (``modal app stop -y``) at the first container startup failure, so a broken image costs
one start instead of a restart loop, and at a wall-clock limit. Exit code: Modal's, or 3 when the watchdog stopped
the app. Everything Modal prints is copied to ``--log``.

    python toolinj/modal/guarded_run.py --log /tmp/smoke.log -- --model <id> --tag base --smoke
"""

import argparse
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

STARTUP_FAILURE = re.compile(r"failed during startup|Runner failed with exit code|repeatedly failing to start")
APP_ID = re.compile(r"\b(ap-[A-Za-z0-9]{10,})\b")
HERE = Path(__file__).resolve().parent


def _stop(app_id: str | None) -> None:
    if app_id:
        print(f"[guard] stopping {app_id}", flush=True)
        subprocess.run(["modal", "app", "stop", "-y", app_id], check=False)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--log", type=Path, required=True)
    ap.add_argument("--max-minutes", type=float, default=45.0)
    ap.add_argument("--script", default="eval_modal.py", help="Modal script in toolinj/modal/")
    ap.add_argument("eval_args", nargs=argparse.REMAINDER, help="arguments after -- go to the Modal script")
    args = ap.parse_args()
    eval_args = args.eval_args[1:] if args.eval_args[:1] == ["--"] else args.eval_args

    start = time.time()
    proc = subprocess.Popen(["modal", "run", str(HERE / args.script), *eval_args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    state = {"app": None, "reason": None}

    def watch_clock() -> None:
        while proc.poll() is None:
            if time.time() - start > args.max_minutes * 60 and not state["reason"]:
                state["reason"] = f"over {args.max_minutes:.0f} min"
                _stop(state["app"])
                proc.terminate()
            time.sleep(5)

    threading.Thread(target=watch_clock, daemon=True).start()
    with args.log.open("w") as log:
        for line in proc.stdout:
            log.write(line)
            log.flush()
            sys.stdout.write(line)
            if state["app"] is None and (m := APP_ID.search(line)):
                state["app"] = m.group(1)
            if STARTUP_FAILURE.search(line) and not state["reason"]:
                state["reason"] = "container startup failure"
                _stop(state["app"])
                proc.terminate()
                break
    try:
        code = proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        code = proc.wait()
    elapsed = time.time() - start
    print(f"[guard] app={state['app']} exit={code} wall={elapsed / 60:.1f} min stopped_by_guard={state['reason']}", flush=True)
    subprocess.run(["modal", "billing", "summary"], check=False)
    sys.exit(3 if state["reason"] else code)


if __name__ == "__main__":
    main()
