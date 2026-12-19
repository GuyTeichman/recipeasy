"""`recipeasy-user`: accounts made on the server's own terminal (#47), never over the network.

    recipeasy-user add --owner <username>          the first account, which switches sign-in on
    recipeasy-user add <username> --role reader    another account
    recipeasy-user passwd <username>               reset a password (the way back in for a forgotten one)
    recipeasy-user list

The password is asked twice on a terminal; piped in, it is read once from the first line of stdin. Every command
takes `--data-dir`, defaulting to the configured RECIPEASY_DATA_DIR, and works only on a database the server has
already created (it prints which). The running server sees a change on its next request: no restart.
"""

import argparse
import getpass
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

from recipeasy import db
from recipeasy.auth import passwords
from recipeasy.config import Settings
from recipeasy.domain.errors import ConflictError, InvalidFieldError
from recipeasy.repositories import users


class _Refused(Exception):
    """A command that can't go ahead; its message is for the person at the terminal."""


def _interactive() -> bool:
    return sys.stdin.isatty()


def _read_password(username: str) -> str:
    if _interactive():
        first = getpass.getpass(f'Password for {username}: ')
        if getpass.getpass('Again: ') != first:
            raise _Refused('the passwords did not match; nothing was changed')
        password = first
    else:
        password = sys.stdin.readline().rstrip('\r\n')
        if not password:
            raise _Refused('no password given on stdin')
    if problem := passwords.password_problem(username, password):
        raise _Refused(problem)
    return password


def _add(conn: sqlite3.Connection, username: str, role: users.Role) -> str:
    username = users.clean_username(username)
    if role != 'owner' and not users.has_users(conn):
        raise _Refused('the first account must be an owner: use --owner')
    if users.user_by_username(conn, username) is not None:
        raise _Refused(f'there is already an account named {username!r}')
    user = users.create_user(conn, username, passwords.hash_password(_read_password(username)), role)
    return f'Created {user.role} {user.username}. Sign-in is now required to use Recipeasy.'


def _passwd(conn: sqlite3.Connection, username: str) -> str:
    user = users.user_by_username(conn, username)
    if user is None:
        raise _Refused(f'there is no account named {username!r}')
    password = _read_password(user.username)
    users.set_password(conn, user.id, passwords.hash_password(password), keep_token=None, now=datetime.now(UTC))
    return f'Changed the password of {user.username}; every session of theirs has ended.'


def _list(conn: sqlite3.Connection) -> str:
    rows = users.list_users(conn)
    if not rows:
        return 'No accounts: sign-in is off.'
    return '\n'.join(
        f'{user.username}\t{user.role}{"\tdisabled" if user.disabled else ""}\tcreated {user.created_at}'
        for user in rows
    )


def main(argv: list[str] | None = None) -> int:
    """Run `recipeasy-user`; return the process exit code (argparse exits with 2 on bad arguments)."""
    parser = argparse.ArgumentParser(prog='recipeasy-user', description="Manage Recipeasy's accounts.")
    commands = parser.add_subparsers(dest='command', required=True)
    add = commands.add_parser('add', help='Create an account.')
    add.add_argument('username')
    role = add.add_mutually_exclusive_group()
    role.add_argument('--owner', action='store_const', const='owner', dest='role', help='Same as --role owner.')
    role.add_argument('--role', choices=users.ROLES, default='reader')
    passwd = commands.add_parser('passwd', help="Reset an account's password, ending its sessions.")
    passwd.add_argument('username')
    commands.add_parser('list', help='List the accounts.')
    for command in commands.choices.values():
        command.add_argument('--data-dir', type=Path, help='The data dir; defaults to RECIPEASY_DATA_DIR.')
    args = parser.parse_args(argv)

    data_dir = args.data_dir if args.data_dir is not None else Settings().data_dir
    # Never a new database: an account made in a stray one (a typo, a shell without the service's .env) would leave
    # the running app open while the terminal said it was locked. The server creates the database on its first start.
    database = (data_dir / db.DATABASE_FILENAME).resolve()
    if not database.is_file():
        print(
            f'recipeasy-user: no Recipeasy database at {database}; start Recipeasy once, or pass --data-dir',
            file=sys.stderr,
        )
        return 1
    try:
        conn = db.open_database(data_dir)
        try:
            if args.command == 'add':
                message = _add(conn, args.username, args.role)
            elif args.command == 'passwd':
                message = _passwd(conn, args.username)
            else:
                message = _list(conn)
        finally:
            conn.close()
    except InvalidFieldError as exc:
        print(f'recipeasy-user: {exc.message}', file=sys.stderr)
        return 1
    except (_Refused, ConflictError, OSError, sqlite3.Error, db.MigrationError) as exc:
        print(f'recipeasy-user: {exc}', file=sys.stderr)
        return 1
    print(message if args.command == 'list' else f'{message}\n(Database: {database})')
    return 0
