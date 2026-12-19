"""SQLite snapshot and restore utilities for the local account portal."""
import argparse
import hashlib
import json
import re
import secrets
import shutil
import sqlite3
import tempfile
from contextlib import ExitStack, closing
from datetime import datetime, timezone
from pathlib import Path

from app.config import settings

SNAPSHOT = re.compile(r"[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}")
WORKSPACE = re.compile(r"[a-f0-9]{32}\.db")


def location(db):
    return db.parent / (db.name + ".backups")


def databases(db):
    folder = db.parent / (db.name + ".users")
    if db.is_symlink() or not db.is_file() or folder.is_symlink():
        raise ValueError("数据库位置无效")
    paths = [db]
    for path in sorted(folder.glob("*.db")):
        if not WORKSPACE.fullmatch(path.name) or path.is_symlink() or not path.is_file():
            raise ValueError("工作区目录包含无法识别的数据库")
        paths.append(path)
    return paths


def checksum(path):
    h = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


ORPHAN = "NOT EXISTS (SELECT 1 FROM jobs WHERE jobs.id=job_embeddings.job_id)"


def orphan_count(con):
    return con.execute(f"SELECT count(*) FROM job_embeddings WHERE {ORPHAN}").fetchone()[0]


def quarantine(con):
    """Move only dangling vectors. Caller owns the transaction and rollback."""
    count = orphan_count(con)
    if count:
        con.execute("""CREATE TABLE IF NOT EXISTS orphan_embeddings AS
            SELECT *, CURRENT_TIMESTAMP AS quarantined_at FROM job_embeddings WHERE 0""")
        saved = con.execute(f"""INSERT INTO orphan_embeddings
            SELECT *, CURRENT_TIMESTAMP FROM job_embeddings WHERE {ORPHAN}""").rowcount
        if saved != count or con.execute(f"DELETE FROM job_embeddings WHERE {ORPHAN}").rowcount != count:
            raise ValueError("缓存隔离数量不一致")
    if con.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("仍存在其他无效外键，已取消隔离")
    return count


def inspect_databases(db):
    paths = databases(db)
    owners = set()
    for path in paths:
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as con:
            if con.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("SQLite 完整性检查失败")
            if con.execute("PRAGMA foreign_key_check").fetchone():
                if path == db and orphan_count(con):
                    raise ValueError("主库存在失效向量缓存，建议先备份并演练，再隔离缓存后复查")
                raise ValueError("发现无效外键")
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"jobs", "resume_docs", "resume_templates", "inbox"} <= tables:
                raise ValueError("核心表缺失")
            if path == db:
                owners = {r[0] for r in con.execute("SELECT workspace FROM accounts")}
            elif path.stem not in owners:
                raise ValueError("存在未关联账户的工作区")
    return {"files":len(paths), "bytes":sum(p.stat().st_size for p in paths)}


def snapshot(db):
    root = location(db)
    if root.is_symlink():
        raise ValueError("备份目录不能是符号链接")
    root.mkdir(mode=0o700, exist_ok=True)
    key = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + secrets.token_hex(4)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / "snapshot"
        stage.mkdir(mode=0o700)
        (stage / (db.name+".users")).mkdir(mode=0o700)
        # Reserve writes across the entire set before copying. Independent readers
        # include committed WAL pages without copying live -wal / -shm files.
        with ExitStack() as locks:
            paths = databases(db)
            for path in paths:
                guard = locks.enter_context(closing(sqlite3.connect(path.as_uri()+"?mode=rw", uri=True, timeout=3)))
                guard.execute("BEGIN IMMEDIATE")
            if paths != databases(db):
                raise ValueError("工作区发生变化，请重新备份")
            for path in paths:
                target = stage / path.relative_to(db.parent)
                with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as src, closing(sqlite3.connect(target)) as dst:
                    src.backup(dst)
                    dst.execute("PRAGMA journal_mode=DELETE")
                    if path == db:
                        dst.execute("DELETE FROM account_sessions")
                        quarantined = quarantine(dst)
                        dst.commit()
        result = inspect_databases(stage/db.name)
        hashes = {p.relative_to(stage).as_posix():checksum(p) for p in databases(stage/db.name)}
        (stage/"manifest.json").write_text(json.dumps({"version":1,"files":hashes}), encoding="utf8")
        stage.rename(root/key)
    return {"id":key, "quarantined":quarantined, **result}


def restore(db, key, destination):
    if not SNAPSHOT.fullmatch(key):
        raise ValueError("无效备份编号")
    root = location(db)
    source = root / key
    manifest = source / "manifest.json"
    if root.is_symlink() or source.is_symlink() or manifest.is_symlink() or not manifest.is_file():
        raise ValueError("未找到有效备份清单")
    if destination.exists() or destination.is_symlink():
        raise ValueError("恢复目录必须是尚不存在的新目录")
    meta = json.loads(manifest.read_text(encoding="utf8"))
    files = {p.relative_to(source).as_posix():p for p in databases(source/db.name)}
    if (not isinstance(meta,dict) or meta.get("version") != 1 or
            not isinstance(meta.get("files"),dict) or files.keys() != meta["files"].keys()):
        raise ValueError("备份文件与清单不一致")
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp)/"restore"
        stage.mkdir(mode=0o700)
        (stage/(db.name+".users")).mkdir(mode=0o700)
        for name, path in files.items():
            shutil.copyfile(path,stage/name)
            if checksum(stage/name) != meta["files"][name]:
                raise ValueError("备份文件校验失败")
        result = inspect_databases(stage/db.name)
        with closing(sqlite3.connect(stage/db.name)) as con:
            con.execute("DELETE FROM account_sessions")
            con.execute("UPDATE collection_runs SET status='中断',finished=CURRENT_TIMESTAMP WHERE status='运行中'")
            if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='collection_steps'").fetchone():
                con.execute("UPDATE collection_steps SET status='中断' WHERE status IN ('等待中','采集中')")
            con.commit()
        stage.rename(destination)
    return result


def drill(db, key):
    with tempfile.TemporaryDirectory(dir=db.parent) as tmp:
        return restore(db, key, Path(tmp)/"trial")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="本机数据库维护")
    sub = parser.add_subparsers(dest="action",required=True)
    sub.add_parser("check")
    sub.add_parser("backup")
    sub.add_parser("verify").add_argument("id")
    command = sub.add_parser("restore")
    command.add_argument("id")
    command.add_argument("destination",type=Path)
    args = parser.parse_args()
    db = settings.resolved_db_path().absolute()
    if args.action == "restore":
        print(restore(db,args.id,args.destination.absolute()))
    elif args.action == "verify":
        print(drill(db,args.id))
    else:
        print(snapshot(db) if args.action=="backup" else inspect_databases(db))
