class FileValidationError(Exception):
    """Base class for all file validation errors."""


class InvalidExtensionError(FileValidationError):
    pass


class InvalidMimeTypeError(FileValidationError):
    pass


class FileTooLargeError(FileValidationError):
    pass


class UnsafeFilenameError(FileValidationError):
    pass
