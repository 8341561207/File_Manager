"""Shared application exception definitions."""

class ApplicationError(Exception):
    """Base exception for expected application-level errors."""

class ClientNotFoundError(ApplicationError):
    """The requested client does not exist or is inactive."""

class DuplicateClientError(ApplicationError):
    """A client identifier is already registered."""

class DuplicateFileError(ApplicationError):
    """Raised when a duplicate file is detected."""

class InvalidClientPrefixError(ApplicationError):
    """Raised when a filename prefix cannot be resolved or authorized."""

class UnsupportedFileError(ApplicationError):
    """Raised when an unsupported file type is uploaded."""

class StorageError(ApplicationError):
    """Raised when object storage operations fail."""

class FileNotFoundError(ApplicationError):
    """The requested file does not exist."""

class FileUnavailableError(ApplicationError):
    """File metadata exists but its object is unavailable."""

class InvalidFileContentError(ApplicationError):
    """File bytes do not match the claimed supported format."""

class FileSizeExceededError(ApplicationError):
    """Upload is larger than the configured limit."""

class StandardVersionNotFoundError(ApplicationError):
    """The exact standard version does not exist for the client."""

class StandardNotApprovedError(ApplicationError):
    """Only approved standards may become current."""

class FileVersionNotFoundError(ApplicationError):
    """The requested logical-file version does not exist for the client."""

class FileVersionNotEligibleError(ApplicationError):
    """The candidate version is not pending or has no recorded approval."""

class StaleFileVersionError(ApplicationError):
    """The current version changed after the candidate was reviewed."""

class ReviewNotFoundError(ApplicationError):
    """The requested review does not exist."""

class ReviewConflictError(ApplicationError):
    """A review already has a conflicting decision or state."""
