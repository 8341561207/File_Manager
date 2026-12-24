"""Client registration and configurable filename-prefix identification."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from backend.database.models.clients import Client
from backend.core.exceptions import DuplicateClientError, ClientNotFoundError, InvalidClientPrefixError

async def register_client(db: AsyncSession, client_name: str, client_prefix: str) -> Client:
    prefix = client_prefix.strip()
    if not prefix or len(prefix) > 30:
        raise InvalidClientPrefixError("Client prefix must contain 1 to 30 characters.")
    existing = await db.scalar(select(Client).where(Client.client_prefix == prefix))
    if existing:
        raise DuplicateClientError("A client with this prefix already exists.")
    client = Client(client_name=client_name.strip(), client_prefix=prefix)
    db.add(client)
    await db.flush()
    return client

async def get_client(db: AsyncSession, client_id) -> Client:
    client = await db.get(Client, client_id)
    if client is None or not client.is_active:
        raise ClientNotFoundError("Client was not found or is inactive.")
    return client

class FilenamePrefixIdentifier:
    """Resolve an exact prefix. Default rule is text before the first underscore."""
    def __init__(self, separator: str | None = None):
        self.separator = separator

    async def identify(self, db: AsyncSession, filename: str) -> Client:
        name = filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].rsplit(".", 1)[0]
        prefix = name.split(self.separator, 1)[0] if self.separator else name.split("_", 1)[0]
        client = await db.scalar(select(Client).where(
            Client.client_prefix == prefix, Client.is_active.is_(True)))
        if client is None:
            raise InvalidClientPrefixError("Filename does not match an active client prefix.")
        return client
