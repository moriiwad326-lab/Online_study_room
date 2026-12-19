"""招待（新規登録を許すメールアドレス）を管理する CLI。

招待はここで直接作るほか、Web の招待申請を管理者が承認しても作られる。
Web で承認できる管理者を決めるのはここだけ（grant-admin / revoke-admin）。

使い方:
    python -m System.admin invite someone@gmail.com          # 新しい人を招待する
    python -m System.admin invite someone@gmail.com --user 2 # 旧アカウント（ID 2）に結び付ける
    python -m System.admin uninvite someone@gmail.com        # 未使用の招待を取り消す
    python -m System.admin list                              # 招待とユーザーの一覧
    python -m System.admin grant-admin 1                     # ユーザー 1 を管理者にする（Web で招待申請を承認できる）
    python -m System.admin revoke-admin 1                    # 管理者から外す
    python -m System.admin create-demo onsta-demo            # デモ用アカウントを作り、パスワードを表示する
    python -m System.admin reset-demo-password onsta-demo    # デモ用アカウントのパスワードを作り直す
    python -m System.admin disable-demo onsta-demo           # デモ用アカウントに ID/パスワードで入れなくする

デモ用アカウントは審査・発表などで見せる共有アカウントで、ID とパスワードを知っていれば誰でも入れる。
パスワードは表示したときにしか分からない（DB には scrypt したものだけを保存する）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional

from .auth import AuthError, AuthStore
from .db import DEFAULT_DB_PATH


def _print_list(store: AuthStore) -> None:
    print("未使用の招待:")
    invitations = store.list_invitations()
    if not invitations:
        print("  （なし）")
    for invite in invitations:
        link = f"  → ユーザー {invite['user_id']} に結び付ける" if invite["user_id"] else ""
        print(f"  {invite['email']}{link}")

    print("ユーザー:")
    users = store.list_users()
    if not users:
        print("  （なし）")
    for user in users:
        name = user["nickname"] or "（ニックネーム未設定）"
        if user["demoLoginId"]:
            print(f"  {user['id']}: [デモ用] ID={user['demoLoginId']} / {name}")
        elif user["linked"]:
            admin = " [管理者]" if user["isAdmin"] else ""
            print(f"  {user['id']}: {user['email']} / {name}{admin}")
        else:
            print(f"  {user['id']}: [未結び付け・ログイン不可] 旧ログインID={user['legacyLoginId']} / {name}")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m System.admin", description="Onsta の招待を管理する")
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help="ユーザー情報を保存する SQLite ファイル")
    commands = parser.add_subparsers(dest="command", required=True)

    invite = commands.add_parser("invite", help="Google アカウントのメールアドレスを招待する")
    invite.add_argument("email")
    invite.add_argument("--user", type=int, help="このメールアドレスを結び付ける旧アカウントの ID（list で確認）")

    uninvite = commands.add_parser("uninvite", help="未使用の招待を取り消す")
    uninvite.add_argument("email")

    commands.add_parser("list", help="招待とユーザーの一覧を出す")

    grant = commands.add_parser("grant-admin", help="ユーザーを管理者にする（Web で招待申請を承認できる）")
    grant.add_argument("user_id", type=int)
    revoke = commands.add_parser("revoke-admin", help="ユーザーを管理者から外す")
    revoke.add_argument("user_id", type=int)
    demo = commands.add_parser("create-demo", help="ID とパスワードで入れるデモ用アカウントを作る")
    demo.add_argument("login_id")
    demo.add_argument("--nickname", default="デモ用アカウント")
    reset = commands.add_parser("reset-demo-password", help="デモ用アカウントのパスワードを作り直す")
    reset.add_argument("login_id")
    disable = commands.add_parser("disable-demo", help="デモ用アカウントに ID/パスワードで入れなくする（データは残す）")
    disable.add_argument("login_id")
    args = parser.parse_args(argv)

    # 出力をファイルにリダイレクトしても、絵文字入りのニックネームなどで止まらないように
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    store = AuthStore(Path(args.db))
    try:
        if args.command == "invite":
            email = store.invite(args.email, args.user)
            target = f"（ログインするとユーザー {args.user} に結び付きます）" if args.user else ""
            print(f"{email} を招待しました{target}")
        elif args.command == "uninvite":
            if not store.uninvite(args.email):
                print(f"{args.email} の招待はありません")
                return 1
            print(f"{args.email} の招待を取り消しました")
        elif args.command in ("grant-admin", "revoke-admin"):
            granted = args.command == "grant-admin"
            store.set_admin(args.user_id, granted)
            print(f"ユーザー {args.user_id} を管理者{'にしました' if granted else 'から外しました'}")
        elif args.command == "create-demo":
            user, password = store.create_demo_account(args.login_id, args.nickname)
            print(f"デモ用アカウント（ユーザー {user['id']}）を作りました")
            print(f"  ID:         {args.login_id.strip().lower()}")
            print(f"  パスワード: {password}")
            print("パスワードは今しか表示されません")
        elif args.command == "reset-demo-password":
            password = store.reset_demo_password(args.login_id)
            print(f"新しいパスワード: {password}（ログイン中の人はログアウトされました）")
        elif args.command == "disable-demo":
            store.disable_demo_login(args.login_id)
            print(f"{args.login_id} では入れなくしました（ログイン中の人もログアウトされました）")
        else:
            _print_list(store)
    except AuthError as err:
        print(f"エラー: {err.message}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
