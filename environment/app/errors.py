"""Transport shaped errors for the OTA controller.

Every error carries an HTTP status, a stable machine readable code and
a JSON ready body so the HTTP layer stays a thin translation shell.
"""


class ServiceError(Exception):
    """Base class for errors that map onto an HTTP response."""

    status = 500
    code = "internal_error"

    def __init__(self, message):
        super().__init__(message)
        self.message = str(message)

    def body(self):
        """JSON ready error body."""
        return {"error": self.code, "detail": self.message}


class ValidationError(ServiceError):
    """A request field failed validation."""

    status = 400
    code = "validation_error"

    def __init__(self, field, message):
        super().__init__(message)
        self.field = str(field)

    def body(self):
        return {"error": self.code, "field": self.field, "detail": self.message}


class NotFoundError(ServiceError):
    """The addressed record does not exist."""

    status = 404
    code = "not_found"


class ConflictError(ServiceError):
    """The request conflicts with current registry state."""

    status = 409
    code = "conflict"


class OverloadError(ServiceError):
    """The controller is shedding load; retry after the given delay."""

    status = 503
    code = "overloaded"

    def __init__(self, retry_after_seconds):
        super().__init__("controller is shedding load")
        self.retry_after = int(retry_after_seconds)

    def body(self):
        return {"error": self.code, "retry_after": self.retry_after}


_STATUS_BY_CODE = {
    "validation_error": 400,
    "not_found": 404,
    "conflict": 409,
    "manifest_rejected": 422,
    "overloaded": 503,
    "internal_error": 500,}


def status_for_code(code):
    """HTTP status registered for a machine readable error code."""
    return _STATUS_BY_CODE.get(str(code), 500)


def is_retryable(error):
    """True when a client may retry the same request later."""
    return isinstance(error, OverloadError)


def error_response(error):
    """Translate an error into a (status, body, headers) triple."""
    if isinstance(error, OverloadError):
        return error.status, error.body(), {"Retry-After": str(error.retry_after)}
    if isinstance(error, ServiceError):
        return error.status, error.body(), {}
    return 500, {"error": "internal_error", "detail": str(error)}, {}
