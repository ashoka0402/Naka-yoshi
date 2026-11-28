"""Launch the two loopback-only development processes on Windows/Linux/macOS."""

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--livekit",
        nargs="?",
        const="livekit-server",
        help="Start the installed local LiveKit server, optionally by path",
    )
    options = parser.parse_args()
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit("Install Node.js 22.9+ and run npm ci first.")
    environment = {**os.environ, "NEXT_TELEMETRY_DISABLED": "1"}
    if options.livekit:
        environment.update(
            LIVEKIT_URL="ws://127.0.0.1:7880",
            LIVEKIT_API_KEY="devkey",
            LIVEKIT_API_SECRET="development-only-change-this-secret-123456",
        )
    group = (
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        if os.name == "nt"
        else {
            "start_new_session": True,
        }
    )
    children = []
    try:
        if options.livekit:
            server = shutil.which(options.livekit)
            if not server:
                raise SystemExit(
                    "Install livekit-server or pass its executable path after --livekit."
                )
            children.append(
                subprocess.Popen(
                    [server, "--config", str(ROOT / "infra/livekit.yaml")],
                    cwd=ROOT,
                    env=environment,
                    **group,
                )
            )
        children.append(
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "services.api.app:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8000",
                    "--no-access-log",
                ],
                cwd=ROOT,
                env=environment,
                **group,
            )
        )
        children.append(subprocess.Popen([npm, "run", "dev"], cwd=ROOT, env=environment, **group))
        print("\nAI Group Friends: http://127.0.0.1:3000\nCtrl+C stops both processes.", flush=True)
        while all(child.poll() is None for child in children):
            time.sleep(0.25)
    except KeyboardInterrupt:
        pass
    finally:
        for child in children:
            if child.poll() is None:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(child.pid), "/T", "/F"],
                        check=False,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                else:
                    os.killpg(child.pid, signal.SIGTERM)
        for child in children:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    main()
