"""Review workflow exception types."""


class ReviewError(Exception):
    """Base expected review workflow error."""


class ReviewNotFoundError(ReviewError):
    pass


class ReviewConflictError(ReviewError):
    pass


class ReviewInvalidTransitionError(ReviewError):
    pass


class ReviewReconsiderationNotAllowedError(ReviewError):
    pass
