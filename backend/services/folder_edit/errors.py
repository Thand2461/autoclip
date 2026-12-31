"""Failures the page can explain. ``code`` maps to a ``folder_edit.error.<code>`` UI string."""


class EditError(RuntimeError):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


class Cancelled(Exception):
    pass
