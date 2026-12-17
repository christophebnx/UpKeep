"""Errors of the storage layer."""


class StorageError(Exception):
    """A persistence operation failed. Base of every storage error."""


class MigrationError(StorageError):
    """A schema migration could not be applied; the database was left as it was."""


class BackupError(StorageError):
    """A database snapshot could not be taken."""


class CorruptDatabaseError(BackupError):
    """The database failed the integrity check: it is neither backed up nor touched."""


class DeviceNameTakenError(StorageError):
    """An active device already has this name (unique index on active names)."""


class NameTakenError(StorageError):
    """A unique constraint of the catalog refused a write (variable code, exercise name, alias)."""


class SessionOpenError(StorageError):
    """The user already has an open session (partial unique index `uq_session_one_open`)."""


class CiqualFileError(StorageError):
    """A CIQUAL file is missing, ambiguous, unreadable or malformed (N2, D-130)."""
