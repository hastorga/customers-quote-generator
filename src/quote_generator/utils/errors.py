from __future__ import annotations


class UserError(ValueError):
    """A refusal written for the person asking for the quote.

    Its message is sent to the client with a 400. Any other exception is a fault
    of the service: it is logged and answered with a generic message, because its
    text can name tables, queries or settings.

    detail is for the log only: what failed, when the message is too general to tell.
    """

    def __init__(self, message: str, *, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail
