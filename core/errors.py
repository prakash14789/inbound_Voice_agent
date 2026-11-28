class ProviderError(Exception):
    """Base error raised by vendor adapters."""


class ProviderTimeout(ProviderError):
    """Raised when a vendor call exceeds its configured timeout."""


class ProviderRateLimited(ProviderError):
    """Raised when a vendor rejects a request due to rate or quota limits."""


class ProviderBadOutput(ProviderError):
    """Raised when a vendor returns malformed or unusable output."""


class ProviderDown(ProviderError):
    """Raised when a vendor service is unavailable or unreachable."""
