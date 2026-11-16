"""Run the local FastAPI and Next.js dev servers in one terminal."""

import os
import shutil
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"


def interrupt(_signum, _frame) -> None:
    raise KeyboardInterrupt


def stop_server(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return

    with suppress(OSError):
        if WINDOWS:
            process.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            os.killpg(process.pid, signal.SIGTERM)

    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        if WINDOWS:
            subprocess.run(
                ["taskkill.exe", "/pid", str(process.pid), "/t", "/f"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if process.poll() is None:
                process.kill()
        else:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
        process.wait()


def main() -> int:
    npm = shutil.which("npm.cmd" if WINDOWS else "npm")
    if not npm:
        print("Install Node.js and npm before running the frontend.", file=sys.stderr)
        return 1
    if not (ROOT / "client" / "node_modules" / "next" / "package.json").is_file():
        print("Install frontend dependencies with `npm --prefix client ci`.", file=sys.stderr)
        return 1

    servers = {
        "Backend": [
            sys.executable, "-m", "uvicorn", "src.main:app", "--reload",
            "--host", "127.0.0.1", "--port", "8000",
        ],
        "Frontend": [npm, "--prefix", "client", "run", "dev", "--", "--hostname", "127.0.0.1", "--port", "3000"],
    }
    processes = {}
    options = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS else {"start_new_session": True}
    try:
        for name, command in servers.items():
            processes[name] = subprocess.Popen(command, cwd=ROOT, **options)
        print("Frontend: http://localhost:3000 | Backend: http://localhost:8000/docs", flush=True)
        while True:
            for name, process in processes.items():
                code = process.poll()
                if code is not None:
                    print(f"{name} stopped (exit {code}). Shutting down the dev servers.", file=sys.stderr)
                    return code if code > 0 else 1
            time.sleep(0.2)
    except KeyboardInterrupt:
        return 0
    except OSError as error:
        print(f"Could not start the dev servers: {error}", file=sys.stderr)
        return 1
    finally:
        for process in reversed(processes.values()):
            stop_server(process)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    if WINDOWS:
        signal.signal(signal.SIGBREAK, interrupt)
    raise SystemExit(main())
