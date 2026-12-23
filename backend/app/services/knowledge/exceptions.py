class KnowledgeError(Exception):
    """Base class for all Knowledge Library exceptions."""


class DuplicateDocumentError(KnowledgeError):
    """Raised when a document with the same stored file already exists."""


class UnsupportedDocumentError(KnowledgeError):
    """Raised when attempting to ingest an unsupported document type."""


class DocumentProcessingError(KnowledgeError):
    """Raised when a document cannot be extracted, chunked, or indexed."""
