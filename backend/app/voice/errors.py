class ProviderFailure(Exception):
    def __init__(self, retryable: bool = False, *, reason: str = "provider",
                 retry_after: float | None = None, local_fallback: bool = False):
        super().__init__("Voice provider request failed")
        self.retryable = retryable
        self.reason = reason
        self.retry_after = retry_after
        self.local_fallback = local_fallback
