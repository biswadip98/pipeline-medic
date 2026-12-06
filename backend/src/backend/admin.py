"""uv run medic-admin create-user --name <name> --role <role>
uv run medic-admin rotate-token --name <name>
uv run medic-admin link-github --name <name> --github <login>

Users are made here, on the machine that holds the database, and nowhere in the
API: the first admin could not exist otherwise, and a stolen token cannot make
more users.
"""

import argparse
import re
import sys

import psycopg
from agent.propose import load_settings
from agent.rag.store import DEFAULT_URL

from backend import store
from backend.db import ROLES, connect, init_db
from backend.github_login import GitHubUnavailable, LoginLookup, lookup_login

NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,62}")


def name_type(text: str) -> str:
    if not NAME.fullmatch(text):
        raise argparse.ArgumentTypeError(
            "use 1 to 63 lowercase letters, digits, '.', '_' or '-'"
        )
    return text


def create_user(url: str, name: str, role: str) -> str:
    init_db(url)
    with connect(url) as connection:
        token = store.create_user(connection, name, role)
        store.audit(
            connection, "user.created", actor="medic-admin", user=name, role=role
        )
    return token


def rotate_token(url: str, name: str) -> str | None:
    """Give a user a new token; the old one stops working at once. None if no such user."""
    init_db(url)
    with connect(url) as connection:
        token = store.new_token()
        done = connection.execute(
            "UPDATE users SET token_hash = %s WHERE name = %s RETURNING id",
            (store.hash_token(token), name),
        ).fetchone()
        if done is None:
            return None
        # A lost token may mean a lost browser: end its sessions as well
        connection.execute("DELETE FROM sessions WHERE user_id = %s", (done["id"],))
        store.audit(connection, "user.token_rotated", actor="medic-admin", user=name)
    return token


def link_github(
    url: str, name: str, login: str, lookup: LoginLookup = lookup_login
) -> str | None:
    """Tie a user to a GitHub account. Returns an error text, or None when it worked.

    The numeric id is stored, not just the name: a renamed account's old login
    can be taken by someone else, and must not inherit this user's role.
    """
    try:
        identity = lookup(login)
    except GitHubUnavailable:
        return "GitHub could not be asked. Try again in a moment."
    if identity is None:
        return f"GitHub has no user called {login!r}"
    init_db(url)
    try:
        with connect(url) as connection:
            if not store.link_github(connection, name, identity.id, identity.login):
                return f"no user called {name!r}"
            store.audit(
                connection,
                "user.github_linked",
                actor="medic-admin",
                user=name,
                github_login=identity.login,
            )
    except psycopg.errors.UniqueViolation:
        return f"GitHub user {identity.login!r} is already linked to another user"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="medic-admin")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("create-user", help="add a user and print a token")
    command.add_argument("--name", type=name_type, required=True)
    command.add_argument("--role", choices=ROLES, required=True)
    rotate = commands.add_parser(
        "rotate-token", help="revoke a user's token and print a new one"
    )
    rotate.add_argument("--name", type=name_type, required=True)
    link = commands.add_parser(
        "link-github", help="let a user sign in with a GitHub account"
    )
    link.add_argument("--name", type=name_type, required=True)
    link.add_argument("--github", required=True, help="the GitHub login")
    args = parser.parse_args(argv)
    url = load_settings().get("DATABASE_URL") or DEFAULT_URL
    if args.command == "link-github":
        problem = link_github(url, args.name, args.github)
        if problem:
            print(f"error: {problem}", file=sys.stderr)
            return 1
        print(f"Linked {args.name} to GitHub user {args.github}.")
        return 0
    if args.command == "rotate-token":
        new = rotate_token(url, args.name)
        if new is None:
            print(f"error: no user called {args.name!r}", file=sys.stderr)
            return 1
        print(
            f"Rotated {args.name}. The old token no longer works. New token, shown once:\n{new}"
        )
        return 0
    try:
        token = create_user(url, args.name, args.role)
    except psycopg.errors.UniqueViolation:
        print(f"error: a user called {args.name!r} already exists", file=sys.stderr)
        return 1
    print(f"Created {args.name} ({args.role}). Token, shown once:\n{token}")
    return 0


def run() -> None:
    sys.exit(main())
