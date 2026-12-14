import aioboto3
from botocore.exceptions import BotoCoreError, ClientError

from app.config.settings import settings
from app.core.interfaces.object_storage import IObjectStorage
from app.domain.storage import StoredObject
from app.exceptions.domain_exceptions import ObjectStorageError

# The most keys one DeleteObjects request accepts.
_DELETE_BATCH = 1000


class R2ObjectStorage(IObjectStorage):
    """Object storage backed by Cloudflare R2, via its S3-compatible API.

    R2 speaks the same wire protocol as S3, so the standard S3 client works
    against it unmodified -- only the endpoint URL and region differ from
    AWS. A fresh client is opened per call, matching how ``UnitOfWork`` opens
    a fresh DB session per request rather than pooling one at import time.
    """

    def __init__(self) -> None:
        self._session = aioboto3.Session()

    def _client(self):
        """Open an S3 client against the configured bucket's endpoint."""
        return self._session.client(
            "s3",
            endpoint_url=settings.storage_endpoint_url,
            aws_access_key_id=settings.storage_access_key_id,
            aws_secret_access_key=settings.storage_secret_access_key,
            region_name=settings.storage_region,
        )

    async def save(self, *, key: str, content_type: str, data: bytes) -> None:
        try:
            async with self._client() as s3:
                await s3.put_object(
                    Bucket=settings.storage_bucket,
                    Key=key,
                    Body=data,
                    ContentType=content_type,
                )
        except (BotoCoreError, ClientError) as exc:
            raise ObjectStorageError(key, str(exc)) from exc

    async def list_objects(self, prefix: str) -> list[StoredObject]:
        objects = []
        try:
            async with self._client() as s3:
                paginator = s3.get_paginator("list_objects_v2")
                async for page in paginator.paginate(
                    Bucket=settings.storage_bucket, Prefix=prefix
                ):
                    objects.extend(
                        StoredObject(
                            key=item["Key"],
                            size=item["Size"],
                            last_modified=item["LastModified"],
                        )
                        for item in page.get("Contents", [])
                    )
        except (BotoCoreError, ClientError) as exc:
            raise ObjectStorageError(prefix, str(exc)) from exc
        return objects

    async def delete(self, keys: list[str]) -> list[str]:
        failed = []
        try:
            async with self._client() as s3:
                for start in range(0, len(keys), _DELETE_BATCH):
                    batch = keys[start : start + _DELETE_BATCH]
                    response = await s3.delete_objects(
                        Bucket=settings.storage_bucket,
                        Delete={
                            "Objects": [{"Key": key} for key in batch],
                            "Quiet": True,
                        },
                    )
                    failed.extend(error["Key"] for error in response.get("Errors", []))
        except (BotoCoreError, ClientError) as exc:
            raise ObjectStorageError(keys[0] if keys else "", str(exc)) from exc
        return failed
