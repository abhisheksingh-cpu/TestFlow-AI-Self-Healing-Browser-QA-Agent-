"""The one interface the agent knows about. Providers are interchangeable behind it."""

from typing import Protocol


class LLMError(Exception):
    """The provider failed or timed out.

    transient=True means "temporary, trying again may work" (overload, rate limit, network blip).
    """

    def __init__(self, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = transient


class LLMClient(Protocol):
    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        """Return the model's raw text reply (we ask for JSON). Validation happens elsewhere."""
        ...
