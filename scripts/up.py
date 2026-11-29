#!/usr/bin/env python3
"""Install what is missing, then run Deezer and voice together.

Ctrl+C stops both. Run this from anywhere; the repository root is the parent
of scripts/.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEEZER_VENV = ROOT / ".venv"
VOICE_VENV = ROOT / "backend-voice-service" / ".venv"
ENV_FILE = ROOT / ".env"
ENV_EXAMPLE = ROOT / ".env.example"
VOICE_BUNDLE = ROOT / "dist" / "ragam-voice.js"
REQUIRED = (
    "DEEZER_CLIENT_ID",
    "GRADIUM_API_KEY",
    "LLM_BASE_URL",
    "LLM_API_KEY",
    "LLM_MODEL",
    "VOICE_SERVICE_TOKEN",
)


def venv_python(venv):
    folder = "Scripts" if os.name == "nt" else "bin"
    name = "python.exe" if os.name == "nt" else "python"
    return venv / folder / name


def read_env(path):
    values = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def missing_settings(values):
    missing = [key for key in REQUIRED if not values.get(key)]
    token = values.get("VOICE_SERVICE_TOKEN", "")
    if token and len(token) < 16 and "VOICE_SERVICE_TOKEN" not in missing:
        missing.append("VOICE_SERVICE_TOKEN (16 characters minimum)")
    if values.get("RAGAM_LIVE_VOICE") != "1":
        missing.append("RAGAM_LIVE_VOICE=1")
    return missing


def run(command, **kwargs):
    print("+ " + " ".join(command), flush=True)
    subprocess.run(command, cwd=ROOT, check=True, **kwargs)


def ensure_venv(venv, requirements):
    python = venv_python(venv)
    if python.is_file() and "--install" not in sys.argv:
        return python
    if not python.is_file():
        run([sys.executable, "-m", "venv", str(venv)])
    run([str(python), "-m", "pip", "install", "-r", str(requirements)])
    return python


def ensure_node():
    if VOICE_BUNDLE.is_file() and (ROOT / "node_modules").is_dir() and "--install" not in sys.argv:
        return
    npm = shutil.which("npm")
    if npm is None:
        sys.exit("npm is not on PATH. Install Node.js 22.18 or newer, then run this again.")
    if not (ROOT / "node_modules").is_dir() or "--install" in sys.argv:
        run([npm, "ci"])
    run([npm, "run", "build:voice"])


def ensure_env():
    if not ENV_FILE.is_file():
        if not ENV_EXAMPLE.is_file():
            sys.exit("Missing .env at the repository root.")
        ENV_FILE.write_text(ENV_EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
        sys.exit("Created .env from .env.example. Fill the provider keys, then run this again.")
    missing = missing_settings(read_env(ENV_FILE))
    if missing:
        sys.exit("Fill these in .env, then run this again: " + ", ".join(missing))


def pump(name, stream):
    for line in stream:
        print(f"[{name}] {line}", end="", flush=True)


def listeners(port):
    lsof = shutil.which("lsof")
    if lsof is None:
        return []
    result = subprocess.run(
        [lsof, "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"],
        capture_output=True, text=True, check=False,
    )
    found = []
    for token in result.stdout.split():
        if token.isdigit() and int(token) != os.getpid() and int(token) not in found:
            found.append(int(token))
    return found


def free_ports():
    """Stop whatever is listening on the two ports Ragam binds."""
    ports = (3000, 7861)
    pids = []
    for port in ports:
        for pid in listeners(port):
            if pid not in pids:
                pids.append(pid)
    for pid in pids:
        name = subprocess.run(
            ["ps", "-p", str(pid), "-o", "comm="], capture_output=True, text=True, check=False,
        ).stdout.strip() or "process"
        print(f"Stopping {name} (pid {pid}) to free port 3000 or 7861", flush=True)
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            continue
    deadline = time.time() + 8
    while time.time() < deadline and any(listeners(port) for port in ports):
        time.sleep(0.2)
    for port in ports:
        for pid in listeners(port):
            print(f"Killing pid {pid}; it was still listening on {port}", flush=True)
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                continue
    time.sleep(0.2)


def spawn(name, command, env):
    kwargs = {"cwd": ROOT, "env": env, "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "text": True, "bufsize": 1}
    if os.name == "posix":
        kwargs["start_new_session"] = True
    else:
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    process = subprocess.Popen(command, **kwargs)
    threading.Thread(target=pump, args=(name, process.stdout), daemon=True).start()
    return process


def stop(processes):
    for process in processes:
        if process.poll() is not None:
            continue
        if os.name == "posix":
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                process.terminate()
        else:
            process.terminate()
    deadline = time.time() + 8
    for process in processes:
        remaining = max(0, deadline - time.time())
        try:
            process.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            if os.name == "posix":
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    process.kill()
            else:
                process.kill()


def ready():
    try:
        request = urllib.request.Request(
            "http://127.0.0.1:3000/api/session", headers={"Host": "localhost:3000"}
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            session = json.load(response)
        with urllib.request.urlopen("http://127.0.0.1:7861/health", timeout=2) as response:
            health = json.load(response)
    except (OSError, ValueError, json.JSONDecodeError):
        return False
    flags = {key: session.get(key) for key in ("llmReady", "voiceReady", "liveVoice")}
    voice_ready = health.get("ready")
    if not all(flags.values()) or voice_ready is not True:
        return False
    print(
        "Ragam is up at http://localhost:3000/ragam/\n"
        f"llmReady={flags['llmReady']} voiceReady={flags['voiceReady']} liveVoice={flags['liveVoice']}\n"
        f"voice ready={voice_ready}\n"
        "Ctrl+C stops both.",
        flush=True,
    )
    return True


def main():
    if sys.version_info < (3, 11):
        sys.exit("Python 3.11 or newer is required. The voice service does not start on 3.10.")
    os.chdir(ROOT)
    ensure_env()
    deezer_python = ensure_venv(DEEZER_VENV, ROOT / "backend-deezer" / "requirements.txt")
    voice_python = ensure_venv(VOICE_VENV, ROOT / "backend-voice-service" / "requirements.txt")
    ensure_node()

    child_env = os.environ.copy()
    child_env["PYTHONUNBUFFERED"] = "1"
    voice_env = child_env.copy()
    voice_env["PYTHONPATH"] = str(ROOT / "backend-voice-service" / "src")
    free_ports()
    processes = [
        spawn("deezer", [str(deezer_python), str(ROOT / "backend-deezer" / "app.py")], child_env),
        spawn("voice", [str(voice_python), "-m", "realtime_voice"], voice_env),
    ]
    stopping = False

    def handle_signal(_signum, _frame):
        nonlocal stopping
        stopping = True
        stop(processes)

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    deadline = time.time() + 60
    while not stopping and time.time() < deadline:
        if any(process.poll() is not None for process in processes):
            break
        if ready():
            break
        time.sleep(0.5)
    else:
        if not stopping:
            print("Still starting. Logs are above. Ctrl+C stops both.", flush=True)

    exit_code = 0
    while not stopping and all(process.poll() is None for process in processes):
        time.sleep(0.5)
    if not stopping:
        exit_code = next((process.returncode for process in processes if process.poll() not in (None, 0)), 1)
        stop(processes)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
