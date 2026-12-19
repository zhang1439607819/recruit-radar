"""Run from web/ with the project virtualenv. Uses an isolated SQLite copy."""
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
import json
import secrets

root = Path(__file__).resolve().parents[1]
accounts = "--accounts" in sys.argv
with tempfile.TemporaryDirectory() as tmp:
    database = Path(tmp) / "test.db"
    with sqlite3.connect(f"file:{root}/data/recruit.db?mode=ro", uri=True) as source, sqlite3.connect(database) as target:
        source.backup(target)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
        cwd=root / "backend",
        env=dict(os.environ, DATABASE_PATH=str(database), SCHEDULER_ENABLED="false",
                 ACCOUNT_MODE=str(accounts), EMBEDDING_PROVIDER="local"),
    )
    try:
        url = f"http://127.0.0.1:{port}/"
        for _ in range(100):
            if server.poll() is not None:
                raise RuntimeError("Test server stopped")
            try:
                urllib.request.urlopen(url + "api/health", timeout=1).close()
                break
            except OSError:
                time.sleep(.1)
        else:
            raise TimeoutError(url)
        from docx import Document
        sample = Document()
        sample.add_paragraph("招聘岗位：后端开发，岗位职责：负责招聘平台开发和维护。")
        sample.save(Path(tmp) / "test.docx")
        env = dict(os.environ)
        if accounts:
            name = "admin_" + secrets.token_hex(6)
            password = secrets.token_urlsafe(20)
            req = urllib.request.Request(url+"api/auth/register",
                json.dumps(dict(username=name,password=password)).encode(),
                {"Content-Type":"application/json","X-Radar-Client":"web"})
            urllib.request.urlopen(req, timeout=5).close()
            subprocess.run([sys.executable,"-m","app.manage_account",name,"admin"],
                           cwd=root/"backend",env=dict(env,DATABASE_PATH=str(database)),check=True)
            env.update(TEST_RADAR_ADMIN=name,TEST_RADAR_PASS=password)
        subprocess.run(["node", "accounts.smoke.mjs" if accounts else "smoke.mjs", url, tmp], check=True,env=env)
    finally:
        server.terminate()
        server.wait()
