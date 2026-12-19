"""Local-only transfer of unassigned legacy drafts. Preview is read-only."""
import argparse
import re
import sqlite3
from contextlib import closing

from app.config import settings


def transfer(path, username, apply=False):
    mode = "rw" if apply else "ro"
    with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True)) as con:
        row = con.execute("SELECT workspace FROM accounts WHERE username=?",
                          (username.lower(),)).fetchone()
        if not row or not re.fullmatch("[a-f0-9]{32}", row[0]):
            raise ValueError("找不到账户，请先注册并登录门户")
        target = path.parent / (path.name + ".users") / (row[0] + ".db")
        if not target.is_file():
            raise ValueError("请先登录该账户并打开工作台")
        con.execute("ATTACH DATABASE ? AS dest", (target.as_uri() + "?mode=" + mode,))
        con.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
        if con.execute("SELECT 1 FROM main.sqlite_master WHERE name='legacy_owner'").fetchone():
            owner = con.execute("SELECT workspace FROM legacy_owner").fetchone()
            if owner and owner[0] != row[0]:
                raise ValueError("旧版资料已指定其他账户，取消导入")
        report = {}
        for table, fields in (("resume_templates","id,name,tag,payload_json,updated_at"),
                              ("resume_docs","id,title,template_id,payload_json,updated_at")):
            total = con.execute(f"SELECT count(*) FROM main.{table}").fetchone()[0]
            query = f"SELECT {fields} FROM main.{table} WHERE id NOT IN (SELECT id FROM dest.{table})"
            count = con.execute(f"SELECT count(*) FROM ({query})").fetchone()[0]
            report[table] = (count, total - count)
            if apply:
                con.execute(f"INSERT INTO dest.{table} ({fields}) {query}")
        if apply and any(n for n, _ in report.values()):
            con.execute("CREATE TABLE IF NOT EXISTS legacy_owner(workspace TEXT PRIMARY KEY)")
            con.execute("INSERT OR IGNORE INTO legacy_owner VALUES (?)", row)
            con.commit()
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("username")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        result = transfer(settings.resolved_db_path(), args.username, args.apply)
    except (ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print("目标账户", args.username, "已执行" if args.apply else "仅预览，未写入")
    for key, (added, skipped) in result.items():
        print(key, "新增", added, "同 ID 跳过", skipped)
