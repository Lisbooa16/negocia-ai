from io import BytesIO

from django.conf import settings
from django.core.files.uploadedfile import InMemoryUploadedFile
from django.core.files.uploadhandler import FileUploadHandler

from modules.debts.domain.import_errors import ImportFailureError


class BoundedImportUploadHandler(FileUploadHandler):
    """Installed only for CSV imports, before session authentication checks CSRF."""

    def handle_raw_input(self, input_data, META, content_length, boundary, encoding=None):  # noqa: N803
        if content_length and content_length > settings.IMPORT_MAX_FILE_BYTES + 65536:
            raise ImportFailureError("file_too_large", 413)
        self.files = 0

    def new_file(self, *args, **kwargs):
        super().new_file(*args, **kwargs)
        self.files += 1
        if self.files != 1 or self.field_name != "file":
            raise ImportFailureError("invalid_upload", 400)
        self.buffer = BytesIO()
        self.size = 0

    def receive_data_chunk(self, raw_data, start):
        self.size += len(raw_data)
        if self.size > settings.IMPORT_MAX_FILE_BYTES:
            self.buffer.close()
            raise ImportFailureError("file_too_large", 413)
        self.buffer.write(raw_data)
        return None

    def file_complete(self, file_size):
        self.buffer.seek(0)
        return InMemoryUploadedFile(
            self.buffer, "file", "import.csv", "text/csv", file_size, "utf-8"
        )

    def upload_interrupted(self):
        if hasattr(self, "buffer"):
            self.buffer.close()
