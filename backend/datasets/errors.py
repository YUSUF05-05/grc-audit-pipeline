"""Dataset failures shared by provider implementations and their callers."""


class DatasetError(ValueError):
    """Base class for an unavailable or invalid dataset."""


class DatasetValidationError(DatasetError):
    """A manifest, resource or requested rule view does not match its contract."""


class DatasetIntegrityError(DatasetError):
    """An archived package no longer matches its assessment pin."""


class MissingDatasetResource(DatasetError):
    """A required source file, snapshot or resource has not been supplied."""


class UnsupportedDatasetContract(DatasetValidationError):
    """No registered decoder supports the declared resource contract/version."""
