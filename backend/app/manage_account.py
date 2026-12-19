"""Grant or revoke settings access for an existing local account."""
import argparse
from fastapi import HTTPException
from app.api.admin import Change, modify

from app.api.accounts import initialize
from app.config import settings
from app.db.database import Database


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("username")
    parser.add_argument("role", choices=["admin", "member", "enable", "disable"])
    args = parser.parse_args()
    path = settings.resolved_db_path()
    if not path.is_file():
        parser.error("找不到账户库，请先启动门户并注册")
    db = Database(path)
    initialize(db)
    with db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT id,revision FROM accounts WHERE username=?", (args.username.lower(),)).fetchone()
        if not row:
            parser.error("账户不存在，请先注册")
        try:
            result = modify(con, row["id"], Change(action=args.role, revision=row["revision"]))
        except HTTPException as exc:
            parser.error(exc.detail)
    print("操作完成，账户需重新登录。" if result["changed"] else "账户状态无变化。")


if __name__ == "__main__":
    main()
