"""Shared application exception definitions."""

class ApplicationError(Exception):
    """Base exception for expected application-level errors."""

class DuplicateFileError(ApplicationError):
    """Raised when a duplicate file is detected."""

class InvalidClientPrefixError(ApplicationError):
    """Raised when a filename prefix cannot be resolved or authorized."""

class UnsupportedFileError(ApplicationError):
    """Raised when an unsupported file type is uploaded."""

class StorageError(ApplicationError):
    """Raised when object storage operations fail."""
