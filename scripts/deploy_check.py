"""Exercise a disposable deployment with a real HTTP client and SQLite files."""
import argparse
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time

import httpx

ROOT = Path(__file__).resolve().parents[1]


def run(root, native):
    service = "recruit-radar"
    config = dict(ACCOUNT_MODE="true", SCHEDULER_ENABLED="false",
                  EMBEDDING_PROVIDER="local", PUSH_CHANNEL="none",
                  LLM_API_KEY="", EMBEDDING_API_KEY="")
    (root / ".env").write_text("".join(f"{k}={v}\n" for k, v in config.items()))
    data = root / "data"
    data.mkdir()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(os.environ, **config, RADAR_PORT=str(port), RADAR_DATA_DIR=str(data),
               RADAR_UID=str(os.getuid()), RADAR_GID=str(os.getgid()),
               DATABASE_PATH=str(data / "recruit.db"), RULES_PATH=str(root / "rules/rules.yaml"))
    project = "radar-check-" + secrets.token_hex(5)
    process = None

    def compose(*args):
        subprocess.run(["docker", "compose", "-p", project, "-f", "docker-compose.yml", *args],
                       cwd=root, env=env, check=True)

    def python(*args):
        if native:
            subprocess.run([sys.executable, *args], cwd=root / "backend", env=env, check=True)
        else:
            compose("exec", "-T", service, "python", *args)

    client = httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False,
                          headers={"X-Radar-Client": "web"}, timeout=10)

    def start(folder):
        nonlocal process
        env.update(RADAR_DATA_DIR=str(folder), DATABASE_PATH=str(folder / "recruit.db"))
        if native:
            process = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app",
                                        "--port", str(port), "--log-level", "warning"],
                                       cwd=root / "backend", env=env)
        else:
            compose("up", "-d", "--wait", "--wait-timeout", "90", "--force-recreate")
        for _ in range(100):
            if native and process.poll() is not None:
                raise RuntimeError("Service exited during startup")
            try:
                if client.get("/api/ready").status_code == 200:
                    break
            except httpx.TransportError:
                pass
            time.sleep(.2)
        else:
            raise RuntimeError("Readiness timeout")
        assert client.get("/api/health").json() == {"status": "ok"}
        assert client.get("/api/mode").json()["accounts"]
        assert "/assets/index-" in client.get("/").raise_for_status().text

    def stop(crash=False):
        if native:
            if process and process.poll() is None:
                process.kill() if crash else process.terminate()
                process.wait(timeout=15)
        elif crash:
            compose("kill", service)
        else:
            compose("down", "--timeout", "10")

    def api(method, path, **payload):
        return client.request(method, "/api/" + path, json=payload or None).raise_for_status().json()

    credentials = dict(username="drill", password=secrets.token_hex(16))

    def login():
        client.headers["X-Radar-Session"] = api("POST", "auth/login", **credentials)["session"]

    try:
        if not native:
            compose("build")
        start(data)
        api("POST", "auth/register", **credentials)
        python("-m", "app.manage_account", "drill", "admin")
        python("-c", """from app.config import settings
import sqlite3
with sqlite3.connect(settings.resolved_db_path()) as db:
    db.execute("INSERT INTO jobs(dedup_key,source,title,url,first_seen_at,last_seen_at) VALUES ('one','ncss','test','','','')")
    db.execute("INSERT INTO collection_runs(origin,status) VALUES ('test','运行中')")
""")
        login()
        api("PATCH", "jobs/1", notes="恢复前")
        stop(crash=True)
        start(data)
        python("-c", """from app.config import settings
import sqlite3
with sqlite3.connect(settings.resolved_db_path()) as db:
    assert db.execute("SELECT status FROM collection_runs WHERE origin='test'").fetchone()[0]=='中断'
""")
        assert api("GET", "jobs/1")["notes"] == "恢复前"
        ops = "admin/operations"
        key = api("POST", ops, action="backup")["id"]
        api("POST", ops, action="verify", snapshot=key)
        api("PATCH", "jobs/1", notes="备份之后")
        target = data / "restored"
        python("-m", "app.backups", "restore", key, str(target) if native else "/app/data/restored")
        assert api("GET", "jobs/1")["notes"] == "备份之后"
        stop()
        start(target)
        assert client.get("/api/jobs/1").status_code == 401
        login()
        assert api("GET", "jobs/1")["notes"] == "恢复前"
        assert api("POST", ops, action="check")["files"] == 2
        print("PASS: startup, crash recovery, backup, restore, session invalidation, private notes")
    finally:
        client.close()
        if native:
            stop()
        else:
            compose("down", "--rmi", "local")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--native", action="store_true", help="Use local Python and built web/dist")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Assertions must be enabled")
    with tempfile.TemporaryDirectory(prefix="radar-deploy-") as tmp:
        root = Path(tmp)
        for file in ("Dockerfile", ".dockerignore", "docker-compose.yml", "backend/requirements.txt"):
            (root / file).parent.mkdir(exist_ok=True)
            shutil.copy(ROOT / file, root / file)
        for folder in ["backend/app", "rules", "web/dist" if args.native else "web"]:
            shutil.copytree(ROOT / folder, root / folder, ignore=shutil.ignore_patterns(
                "node_modules", "__pycache__", ".env*", "*.db*", "dist"))
        run(root, args.native)
