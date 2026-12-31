"""Failures the page can explain. ``code`` maps to a ``folder_edit.error.<code>`` UI string."""


class EditError(RuntimeError):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


class Cancelled(Exception):
    pass


def reason(exc: Exception) -> str:
    """Short text that is safe to show, or nothing when the cause is not recognised."""
    from backend.core.llm_telemetry import sanitize_exception_text
    text = sanitize_exception_text(exc)[:300]
    return "" if text == "unknown" else text
