import argparse
import asyncio
import sys
from collections.abc import Sequence
from datetime import UTC, datetime

from pwdlib import PasswordHash
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from doc_version_manager.auth.models import ServiceCredential, User
from doc_version_manager.auth.service import hash_api_key
from doc_version_manager.database import SessionFactory

password_hash = PasswordHash.recommended()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Bootstrap de autenticação")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create_admin = subparsers.add_parser("create-admin")
    create_admin.add_argument("--email", required=True)
    create_admin.add_argument("--password", required=True)

    create_service = subparsers.add_parser("create-service")
    create_service.add_argument("--name", required=True)
    create_service.add_argument("--api-key", required=True)
    return parser


async def create_admin(email: str, password: str) -> bool:
    async with SessionFactory() as session:
        if await session.scalar(select(User.id).where(User.email == email)):
            return False
        session.add(
            User(
                email=email,
                password_hash=password_hash.hash(password),
                is_admin=True,
                status="ACTIVE",
                created_at=datetime.now(UTC),
            )
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            return False
    return True


async def create_service(name: str, api_key: str) -> bool:
    api_key_digest = hash_api_key(api_key)
    async with SessionFactory() as session:
        duplicate = await session.scalar(
            select(ServiceCredential.id).where(
                or_(
                    ServiceCredential.name == name,
                    ServiceCredential.api_key_hash == api_key_digest,
                )
            )
        )
        if duplicate:
            return False
        session.add(
            ServiceCredential(
                name=name,
                api_key_hash=api_key_digest,
                status="ACTIVE",
                created_at=datetime.now(UTC),
            )
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            return False
    return True


async def run_command(arguments: argparse.Namespace) -> bool:
    if arguments.command == "create-admin":
        return await create_admin(arguments.email, arguments.password)
    if arguments.command == "create-service":
        return await create_service(arguments.name, arguments.api_key)
    return False


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    created = asyncio.run(run_command(arguments))
    if not created:
        print("Registro já existe.", file=sys.stderr)
        return 1
    print("Registro criado.")
    return 0


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    raise SystemExit(main())
