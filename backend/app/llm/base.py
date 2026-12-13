"""The one interface the agent knows about. Providers are interchangeable behind it."""

from typing import Protocol


class LLMError(Exception):
    """A provider failure with retry and quota semantics.

    transient=True means retrying the same provider may work. quota_exhausted=True means
    the provider has reported a hard quota boundary (for example, a daily request cap).
    """

    def __init__(
        self,
        message: str,
        *,
        transient: bool = False,
        quota_exhausted: bool = False,
    ) -> None:
        super().__init__(message)
        self.transient = transient
        self.quota_exhausted = quota_exhausted


class LLMClient(Protocol):
    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        """Return the model's raw text reply (we ask for JSON). Validation happens elsewhere."""
        ...
