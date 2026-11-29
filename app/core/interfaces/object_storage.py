from abc import ABC, abstractmethod

from app.domain.storage import StoredObject


class IObjectStorage(ABC):
    """Port for binary objects in external storage.

    Callers own their own key naming (namespacing, extension, uniqueness) --
    this port only knows how to write, list and delete keys and does not
    generate one itself, so it stays reusable across every module that stores a
    file (receipt photos today) against the same underlying bucket.
    """

    @abstractmethod
    async def save(self, *, key: str, content_type: str, data: bytes) -> None:
        """Persist ``data`` under ``key``.

        Raises:
            ObjectStorageError: the backend could not store the object.
        """
        ...

    @abstractmethod
    async def list(self, prefix: str) -> list[StoredObject]:
        """Return every object whose key starts with ``prefix``.

        Raises:
            ObjectStorageError: the backend could not list the objects.
        """
        ...

    @abstractmethod
    async def delete(self, keys: list[str]) -> list[str]:
        """Delete the objects under ``keys`` and return the keys that could not
        be deleted. A key with no object counts as deleted.

        Raises:
            ObjectStorageError: the backend could not be reached.
        """
        ...
