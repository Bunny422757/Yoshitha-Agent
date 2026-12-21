import argparse
import getpass
import os

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api import Slug
from app.config import Settings
from app.models import Organization, User
from app.security import PASSWORD_HASHER


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a local organization and its first account")
    parser.add_argument("--organization", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--email", required=True)
    args = parser.parse_args()
    try:
        slug = TypeAdapter(Slug).validate_python(args.organization)
        email = TypeAdapter(EmailStr).validate_python(args.email).lower()
    except ValidationError:
        parser.error("Use a valid organization slug and email address")
    name = args.name.strip()
    if not 2 <= len(name) <= 120:
        parser.error("Organization name must be 2 to 120 characters")
    password = (os.getenv("YA_BOOTSTRAP_PASSWORD") or getpass.getpass("New administrator password: "))
    if not 12 <= len(password) <= 128:
        parser.error("Password must be 12 to 128 characters")
    settings = Settings()
    if settings.migration_database_url is None:
        parser.error("YA_MIGRATION_DATABASE_URL is required")
    if settings.environment == "production":
        parser.error("This command is for local and test environments")
    engine = create_engine(settings.migration_database_url.get_secret_value(), hide_parameters=True)
    try:
        with Session(engine) as db, db.begin():
            if db.scalar(select(Organization.id).where(Organization.slug == slug)) is not None:
                raise SystemExit("The organization already exists")
            organization = Organization(slug=slug, name=name)
            db.add(organization)
            db.flush()
            db.add(User(organization_id=organization.id, email=email, role="admin",
                        password_hash=PASSWORD_HASHER.hash(password)))
    except SQLAlchemyError:
        raise SystemExit("Database bootstrap failed. Check that migrations ran and the account is new.") from None
    finally:
        engine.dispose()
    print("Created organization and administrator.")


if __name__ == "__main__":
    main()
