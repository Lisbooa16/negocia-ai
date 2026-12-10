from typing import Protocol

from modules.debts.domain.import_row import ImportRow


class CSVParser(Protocol):
    def parse(self, content: bytes) -> tuple[ImportRow, ...]: ...
