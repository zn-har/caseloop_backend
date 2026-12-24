"""Create an administrator from the server's shell.

Sign-up only offers client and advocate accounts, so this command is the only way
to add an administrator. It is deliberately not an HTTP endpoint.

    npm run auth:create-admin -- EMAIL "FULL NAME"

Nobody ever sees a password: the new administrator chooses one from an emailed,
single-use link, which also proves they control the inbox.
"""
import argparse
import secrets
import sys
from uuid import uuid4

from fastapi import HTTPException
from psycopg.conninfo import conninfo_to_dict
from psycopg.errors import UniqueViolation
from psycopg_pool import ConnectionPool, PoolTimeout

from ..auth import supabase
from ..auth.settings import is_production, setting, web_origin
from ..auth.tokens import issue_token
from ..db.database import create_pool, with_service
from ..integrations.mail import send_mail
from ..schemas.auth import normalised_email

EMAIL_TAKEN = "That email already belongs to a Caseloop account. Use a different one."


class AdminNotCreated(Exception):
    pass


def create_admin(pool: ConnectionPool, email: str, name: str) -> str:
    """Create the account and return the token for its choose-a-password link."""
    with with_service(pool) as connection:
        # An existing client or advocate is never promoted: they may already belong to cases.
        if connection.execute("SELECT 1 FROM users WHERE email = %s", (email,)).fetchone():
            raise AdminNotCreated(EMAIL_TAKEN)
    # Supabase requires a password. This one is discarded, so only the emailed link opens the account.
    account_id = supabase.create_user(email, secrets.token_urlsafe(48))
    try:
        with with_service(pool) as connection:
            return save_admin(connection, email, name, account_id)
    except UniqueViolation as error:
        supabase.delete_user(account_id)
        raise AdminNotCreated(EMAIL_TAKEN) from error
    except Exception:
        supabase.delete_user(account_id)  # otherwise this email could never be used again
        raise


def save_admin(connection, email: str, name: str, account_id: str) -> str:
    # No consent record: the administrator has not been shown the terms here.
    admin_id = uuid4()
    connection.execute("INSERT INTO users(id, email, name, role, email_verified) VALUES (%s, %s, %s, 'admin', false)",
                       (admin_id, email, name))
    connection.execute("INSERT INTO accounts(user_id, provider, provider_account_id) VALUES (%s, 'supabase', %s)",
                       (admin_id, account_id))
    # No actor: someone with shell access did this, not a signed-in account.
    connection.execute("INSERT INTO audit_logs(entity_id, entity_type, action) VALUES (%s, 'user', 'admin_created')",
                       (str(admin_id),))
    return issue_token(connection, "password_reset", str(admin_id))


def invitation_email(email: str, token: str) -> tuple[str, str, str]:
    return (email, "Set up your Caseloop administrator account",
            "A Caseloop administrator account was created for you. Choose your password:\n\n"
            f"{web_origin()}/reset-password?token={token}\n\n"
            "This link works once and expires in 30 minutes. If it has expired, ask for a new one:\n"
            f"{web_origin()}/forgot-password\n\n"
            "Each sign-in also needs a code sent to this address.")


def read_arguments(arguments: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="create_admin", description="Create a Caseloop administrator.")
    parser.add_argument("email")
    parser.add_argument("name", help='full name, in quotes: "Asha Rao"')
    parser.add_argument("--yes", action="store_true", help="skip the confirmation question")
    options = parser.parse_args(arguments)
    try:
        options.email = normalised_email(options.email)
    except ValueError as error:
        parser.error(str(error))
    options.name = options.name.strip()
    if not 2 <= len(options.name) <= 120:
        parser.error("The name must be 2 to 120 characters.")
    return options


def confirmed(options: argparse.Namespace, pool: ConnectionPool) -> bool:
    # The database address comes only from the environment while Supabase also reads .env,
    # so a half-configured shell could pair the hosted sign-in service with a local database.
    database = conninfo_to_dict(pool.conninfo)
    print(f"Administrator: {options.name} <{options.email}>\n"
          f"Database:      {database.get('host')}/{database.get('dbname')}\n"
          f"Supabase:      {supabase.project_url()}\n"
          f"Web app:       {web_origin()}")
    return options.yes or input("Create this administrator? [y/N] ").strip().lower() == "y"


def main(arguments: list[str] | None = None) -> int:
    options = read_arguments(arguments)
    if is_production() and not (setting("CASELOOP_SMTP_HOST") and setting("CASELOOP_MAIL_FROM")):
        print("Set CASELOOP_SMTP_HOST and CASELOOP_MAIL_FROM first; the password link is sent by email.",
              file=sys.stderr)
        return 1
    try:
        with create_pool() as pool:
            if not confirmed(options, pool):
                print("Nothing was created.")
                return 1
            token = create_admin(pool, options.email, options.name)
    except HTTPException as error:
        print(error.detail, file=sys.stderr)
        return 1
    except PoolTimeout:
        print("Could not reach the database. Check DATABASE_APP_URL.", file=sys.stderr)
        return 1
    except AdminNotCreated as error:
        print(error, file=sys.stderr)
        return 1
    try:
        send_mail(*invitation_email(options.email, token))
    except Exception as error:  # noqa: BLE001 - the account exists, so say how to finish setting it up
        print(f"The account was created, but the email could not be sent ({error}).\n"
              f"Fix email delivery, then ask for a link at {web_origin()}/forgot-password", file=sys.stderr)
        return 1
    print(f"Administrator created. {options.email} has a link to choose a password.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
