"""Run the local API and static web UI together for project demonstrations."""

from __future__ import annotations

import signal
import subprocess
import sys
import time
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_ROOT = PROJECT_ROOT / "frontend"


def main() -> int:
    commands = [
        (
            "api",
            [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", "8000"],
            PROJECT_ROOT,
        ),
        (
            "frontend",
            [sys.executable, "-m", "http.server", "5500", "--bind", "127.0.0.1", "--directory", str(FRONTEND_ROOT)],
            PROJECT_ROOT,
        ),
    ]
    children: list[tuple[str, subprocess.Popen]] = []
    try:
        for name, command, cwd in commands:
            child = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL)
            children.append((name, child))
            print(f"Started {name} process ({child.pid}).", flush=True)
        print("API:      http://127.0.0.1:8000/health", flush=True)
        print("Frontend: http://127.0.0.1:5500/", flush=True)
        print("Press Ctrl+C once to stop both services.", flush=True)
        while True:
            for name, child in children:
                code = child.poll()
                if code is not None:
                    print(f"The {name} process exited with code {code}; stopping the other service.", flush=True)
                    return int(code or 0)
            time.sleep(0.4)
    except KeyboardInterrupt:
        print("Stopping DeepGuard local services…", flush=True)
        return 0
    finally:
        for _name, child in children:
            if child.poll() is None:
                child.send_signal(signal.SIGTERM)
        for _name, child in children:
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
