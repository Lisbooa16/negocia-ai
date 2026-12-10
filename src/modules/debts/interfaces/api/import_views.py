from uuid import UUID

from django.conf import settings
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from modules.debts.application.use_cases.get_import_batch import GetImportBatch
from modules.debts.application.use_cases.import_portfolio import ImportPortfolio
from modules.debts.domain.contract import technical_reference
from modules.debts.domain.import_errors import ImportFailureError
from modules.debts.infrastructure.importers.csv_import_parser import CSVImportParser
from modules.debts.infrastructure.importers.upload import BoundedImportUploadHandler
from modules.debts.infrastructure.repositories.django_import_repository import (
    DjangoImportRepository,
)
from modules.debts.infrastructure.security.import_fingerprinter import fingerprint
from modules.debts.infrastructure.security.import_rate_limiter import RedisImportRateLimiter
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.identity.interfaces.api.serializers import BUSINESS_ERROR_RESPONSES, CSRF_HEADER

from .import_serializers import (
    ImportBatchResponse,
    ImportErrorResponse,
    ImportRequest,
    ImportResponse,
)
from .portfolio_views import CORRELATION, PortfolioAPIView


class ImportView(PortfolioAPIView):
    parser_classes = (MultiPartParser,)

    def initialize_request(self, request, *args, **kwargs):
        request.upload_handlers = [BoundedImportUploadHandler(request)]
        result = super().initialize_request(request, *args, **kwargs)
        request.audit_action = "import.complete"
        return result

    def initial(self, request, *args, **kwargs):
        # Django's session user is available before DRF's CSRF check, which itself
        # may parse multipart. Authorize and limit before that bounded parsing.
        user = request._request.user
        if user.is_authenticated:
            with authorized_operation(
                user.pk, kwargs["tenant_id"], "debt:import", write=False
            ) as context:
                request.authorized_tenant_context = context
                portfolio_id = self.portfolio_uuid(kwargs["portfolio_id"])
                DjangoImportRepository().portfolio(context, portfolio_id)
                RedisImportRateLimiter().consume_import(user.pk, str(context.tenant_id))
        super().initial(request, *args, **kwargs)

    @extend_schema(
        request=ImportRequest,
        responses={
            201: ImportResponse,
            200: ImportResponse,
            **BUSINESS_ERROR_RESPONSES,
            400: ImportErrorResponse,
            413: ImportErrorResponse,
            429: ImportErrorResponse,
        },
        parameters=[
            CSRF_HEADER,
            CORRELATION,
            OpenApiParameter("Idempotency-Key", str, OpenApiParameter.HEADER, required=True),
            OpenApiParameter("Retry-After", int, OpenApiParameter.HEADER, response=[429]),
        ],
        description="Manager only; session and CSRF. Exactly one multipart file, no extra fields. CSV v1 UTF-8/BOM, comma; fixed header cpf,full_name,contract_reference,debt_reference,original_amount,outstanding_amount,due_date. BRL positive decimals, ISO dates. Maximum 2 MiB/1000 records; 10 attempts/actor and 30/tenant/hour including replays. Atomic import, existing balances preserved using initial V1 comparison. Same key/exact bytes: 200 replay; different bytes: 409. Invalid CSV: 400 with bounded sanitized errors; bytes: 413; quota: 429 Retry-After; unavailable dependencies: 503. Missing/foreign resources: 404. Private/no-store; X-Correlation-ID.",
    )
    def post(self, request, tenant_id, portfolio_id):
        with authorized_operation(
            request.user.pk, tenant_id, "debt:import", write=False
        ) as context:
            request.authorized_tenant_context = context
            portfolio = self.portfolio_uuid(portfolio_id)
            key = technical_reference(request.headers.get("Idempotency-Key", ""))
            if (
                set(request.data) != {"file"}
                or len(request.FILES.getlist("file")) != 1
                or request.POST.getlist("file")
            ):
                raise ImportFailureError("invalid_upload", 400)
            upload = request.FILES["file"]
            try:
                content = upload.read(settings.IMPORT_MAX_FILE_BYTES + 1)
            finally:
                upload.close()
            if len(content) > settings.IMPORT_MAX_FILE_BYTES:
                raise ImportFailureError("file_too_large", 413)
            digest, version = fingerprint(context, portfolio, content)
            rows = CSVImportParser(
                settings.IMPORT_MAX_FILE_BYTES,
                settings.IMPORT_MAX_ROWS,
                settings.IMPORT_MAX_ERRORS,
                settings.IMPORT_MAX_FIELD_CHARS,
            ).parse(content)
            result = ImportPortfolio(DjangoImportRepository()).execute(
                context, portfolio, key, digest, version, rows
            )
            return Response(ImportResponse(result).data, status=200 if result.replayed else 201)


class ImportDetailView(PortfolioAPIView):
    @extend_schema(
        responses={200: ImportBatchResponse, **BUSINESS_ERROR_RESPONSES},
        parameters=[CORRELATION],
        description="Manager only; session. Scoped import summary, no original CSV or fingerprints. Missing/foreign batch or portfolio returns equivalent 404. Private/no-store, X-Correlation-ID.",
    )
    def get(self, request, tenant_id, portfolio_id, batch_id):
        with authorized_operation(
            request.user.pk, tenant_id, "debt:import:read", write=False
        ) as context:
            request.authorized_tenant_context = context
            try:
                batch = UUID(batch_id)
            except ValueError:
                raise ImportFailureError("not_found", 404) from None
            result = GetImportBatch(DjangoImportRepository()).execute(
                context, self.portfolio_uuid(portfolio_id), batch
            )
            return Response(ImportBatchResponse(result).data)
