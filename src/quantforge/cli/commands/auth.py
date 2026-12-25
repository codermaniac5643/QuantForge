# src/quantforge/cli/commands/auth.py
"""
quantforge auth add-user|passwd|users|disable|enable|unlock|end-sessions|events

Users of the local web page. There is no sign-up page: users are made here only.
Passwords are typed at a hidden prompt, never passed as arguments (they would end up in
the shell history).
"""

from __future__ import annotations

from pathlib import Path

import click
from sqlalchemy.exc import SQLAlchemyError

from quantforge.auth.service import AuthError, AuthService, build_service


def _service() -> AuthService:
    try:
        return build_service(Path.cwd())
    except AuthError as error:
        raise click.ClickException(str(error)) from error


def _run(action):
    try:
        return action()
    except AuthError as error:
        raise click.ClickException(str(error)) from error
    except SQLAlchemyError as error:
        raise click.ClickException(f"database error ({type(error).__name__}); "
                                   "is migration 006 applied? run: alembic upgrade head") from error


def _password(service: AuthService) -> str:
    return click.prompt(f"Password (at least {service.settings.min_password_length} characters)",
                        hide_input=True, confirmation_prompt=True)


@click.group("auth")
def auth_group() -> None:
    """Users of the local web page (sign-in)."""


@auth_group.command("add-user")
@click.argument("username")
@click.option("--email", default=None, help="Optional email address.")
@click.option("--admin", is_flag=True, help="Make this user an admin.")
def add_user_cmd(username: str, email: str | None, admin: bool) -> None:
    """Create a user; you are asked for the password twice."""
    service = _service()
    _run(lambda: service.add_user(username, _password(service), email=email, admin=admin))
    click.echo(f"user {username.strip().lower()} created; sign in at http://127.0.0.1:8765/signin/")


@auth_group.command("make-admin")
@click.argument("username")
def make_admin_cmd(username: str) -> None:
    """Give a user the admin role: and the user screens."""
    _run(lambda: _service().set_admin(username, True))
    click.echo("admin")


@auth_group.command("remove-admin")
@click.argument("username")
def remove_admin_cmd(username: str) -> None:
    """Take the admin role away (the last admin cannot be removed)."""
    _run(lambda: _service().set_admin(username, False))
    click.echo("no longer an admin")


@auth_group.command("passwd")
@click.argument("username")
def passwd_cmd(username: str) -> None:
    """Change a password. Every open session of the user is ended."""
    service = _service()
    ended = _run(lambda: service.set_password(username, _password(service)))
    click.echo(f"password changed; {ended} open session(s) ended")


@auth_group.command("users")
def users_cmd() -> None:
    """List users, whether they are locked or disabled, and their open sessions."""
    rows = _run(_service().users)
    if not rows:
        click.echo("no users yet: run `quantforge auth add-user <name>`")
    for u in rows:
        state = "DISABLED" if u["disabled"] else (f"locked until {u['locked_until']:%H:%M}" if u["locked_until"]
                                                  else "active")
        last = f"{u['last_login_at']:%Y-%m-%d %H:%M}" if u["last_login_at"] else "never"
        click.echo(f"{u['username']:<20} {state:<22} last sign-in {last:<17} open sessions {u['open_sessions']}"
                   f"  {u['email'] or ''}{'  [admin]' if u['is_admin'] else ''}")


@auth_group.command("disable")
@click.argument("username")
def disable_cmd(username: str) -> None:
    """Stop a user signing in, and end their sessions."""
    _run(lambda: _service().set_disabled(username, True))
    click.echo("disabled")


@auth_group.command("enable")
@click.argument("username")
def enable_cmd(username: str) -> None:
    """Let a disabled user sign in again."""
    _run(lambda: _service().set_disabled(username, False))
    click.echo("enabled")


@auth_group.command("unlock")
@click.argument("username")
def unlock_cmd(username: str) -> None:
    """Lift a lock from too many wrong passwords."""
    _run(lambda: _service().unlock(username))
    click.echo("unlocked")


@auth_group.command("end-sessions")
@click.argument("username")
def end_sessions_cmd(username: str) -> None:
    """Sign a user out everywhere."""
    click.echo(f"{_run(lambda: _service().end_sessions(username))} session(s) ended")


@auth_group.command("events")
@click.option("--limit", default=30, show_default=True, type=click.IntRange(1, 1000))
def events_cmd(limit: int) -> None:
    """Recent sign-ins, failures, locks and user changes (newest first)."""
    for e in _run(lambda: _service().events(limit)):
        click.echo(f"{e.at.astimezone():%Y-%m-%d %H:%M:%S}  {e.username:<16} {e.event:<16} {e.detail or ''}")
