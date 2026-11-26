"""Exception types."""
from __future__ import annotations


class MapperError(ValueError):
    """Base class for all errors raised by this package."""


class CanonicalError(MapperError):
    """A value cannot be serialised canonically."""


class MappingError(MapperError):
    """An input record cannot be mapped."""


class PrivacyError(MapperError):
    """An input record contains data the privacy gate refuses to map. Messages name paths, never values."""
