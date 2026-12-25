"""A refusal that the caller can act on. The API, the command line and MCP all show it as text."""


class Refused(Exception):
    """Factkeeper understood the request and will not do it."""

    status = 422

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint

    def __str__(self) -> str:
        return f"{self.message} {self.hint}".strip()


class NotFound(Refused):
    status = 404


class Conflict(Refused):
    status = 409


class NotSignedIn(Refused):
    status = 401


class NotAllowed(Refused):
    status = 403


class TooMany(Refused):
    status = 429


class Unavailable(Refused):
    """Something that Factkeeper depends on does not answer. Trying again may help."""

    status = 503
