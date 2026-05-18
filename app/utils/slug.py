from __future__ import annotations

from slugify import slugify as _slugify


def slugify(text: str, max_length: int = 80) -> str:
    """Stable slug for URLs and unique constraints."""
    return _slugify(text or "", max_length=max_length, lowercase=True, separator="-")
