from uuid import UUID

from drf_spectacular.utils import extend_schema
from rest_framework.response import Response

from modules.agreements.domain.consent import AcceptOfferCommand
from modules.agreements.infrastructure.repository import DjangoAgreementRepository
from modules.consumer_access.interfaces.api.views import ERRORS, HEADERS
from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.interfaces.api.views import KEY_HEADER, NegotiationView

from .serializers import (
    AcceptRequest,
    AgreementResponse,
    PresentationResponse,
    ReceiptResponse,
)


class TermsView(NegotiationView):
    audit_action = "agreement.terms.read"

    @extend_schema(
        responses={200: PresentationResponse, **ERRORS, 409: ERRORS[400]}, parameters=HEADERS[1:]
    )
    def get(self, request, session_id, revision_id, option_id):
        context = self.context(request)
        self.empty_query(request)
        return Response(
            DjangoAgreementRepository().terms(context, session_id, revision_id, option_id)
        )


class AcceptView(NegotiationView):
    audit_action = "agreement.accept"

    @extend_schema(
        request=AcceptRequest,
        responses={201: AgreementResponse, 200: AgreementResponse, **ERRORS, 409: ERRORS[400]},
        parameters=[KEY_HEADER, *HEADERS],
    )
    def post(self, request, session_id):
        context = self.context(request)
        self.empty_query(request)
        data = request.data
        if (
            type(data) is not dict
            or set(data) != set(AcceptRequest().fields)
            or type(data.get("expected_session_version")) is not int
            or type(data.get("terms_schema_version")) is not int
            or data.get("accepted") is not True
            or any(
                type(data.get(k)) is not str
                for k in ("offer_revision_id", "offer_option_id", "terms_hash")
            )
        ):
            raise NegotiationError("invalid_request", 400)
        serializer = AcceptRequest(data=data)
        if not serializer.is_valid():
            raise NegotiationError("invalid_request", 400)
        command = AcceptOfferCommand(
            session_id=session_id, idempotency_key=self.key(request), **serializer.validated_data
        )
        result = DjangoAgreementRepository().accept(context, command)
        return Response(result, status=200 if result["replayed"] else 201)


class AgreementView(NegotiationView):
    audit_action = "agreement.read"

    @extend_schema(responses={200: AgreementResponse, **ERRORS}, parameters=HEADERS[1:])
    def get(self, request, agreement_id: UUID):
        context = self.context(request)
        self.empty_query(request)
        return Response(DjangoAgreementRepository().get(context, agreement_id))


class ReceiptView(NegotiationView):
    audit_action = "agreement.receipt.read"

    @extend_schema(responses={200: ReceiptResponse, **ERRORS}, parameters=HEADERS[1:])
    def get(self, request, agreement_id: UUID):
        context = self.context(request)
        self.empty_query(request)
        return Response(DjangoAgreementRepository().get(context, agreement_id, receipt=True))
