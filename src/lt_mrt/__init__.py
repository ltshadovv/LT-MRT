"""LT MRT — check whether a Google Maps review is still shown."""

from lt_mrt.checker import (
    ERROR,
    LIVE,
    REMOVED,
    UNSUPPORTED,
    GoogleMapsReviewChecker,
    ReviewCheckResult,
    check_review,
)

__version__ = "1.0.0"

__all__ = [
    "ERROR",
    "LIVE",
    "REMOVED",
    "UNSUPPORTED",
    "GoogleMapsReviewChecker",
    "ReviewCheckResult",
    "__version__",
    "check_review",
]
