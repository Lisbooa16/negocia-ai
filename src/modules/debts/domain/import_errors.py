from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ImportErrorDetail:
    line: int
    field: str
    code: str


class InvalidImportError(Exception):
    def __init__(self, errors: tuple[ImportErrorDetail, ...], truncated: bool = False) -> None:
        self.errors, self.truncated = errors, truncated
        super().__init__("Import rejected")


class ImportFailureError(Exception):
    def __init__(self, code: str, status: int, retry_after: int | None = None) -> None:
        self.code, self.status, self.retry_after = code, status, retry_after
        super().__init__("Import rejected")
