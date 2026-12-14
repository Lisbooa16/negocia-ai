from drf_spectacular.utils import extend_schema
from rest_framework.response import Response

from modules.agreements.infrastructure.django.models import Agreement
from modules.agreements.infrastructure.repository import DjangoAgreementRepository
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.store import consumer_event
from modules.consumer_access.interfaces.api.views import ERRORS, HEADERS
from modules.negotiation.interfaces.api.views import KEY_HEADER, NegotiationView
from modules.payments.domain.contracts import PaymentError
from modules.payments.infrastructure.charges import DjangoCharges, initialize
from modules.payments.infrastructure.django.models import InstallmentPaymentState

from .serializers import ChargeResponse, PaymentStatusResponse


class PaymentView(NegotiationView):
    audit_action = "payment.charge.read"

    def handle_exception(self, exc):
        if isinstance(exc, PaymentError):
            exc = ConsumerAccessError(exc.code, exc.status)
        return super().handle_exception(exc)


class CreateChargeView(PaymentView):
    audit_action = "payment.charge.reserve"

    @extend_schema(
        request=None,
        responses={
            201: ChargeResponse,
            200: ChargeResponse,
            202: ChargeResponse,
            409: ERRORS[400],
            **ERRORS,
        },
        parameters=[KEY_HEADER, *HEADERS],
    )
    def post(self, request, agreement_id, installment_id):
        context = self.context(request)
        self.empty_query(request)
        if type(request.data) is not dict or request.data:
            raise PaymentError("invalid_request", 400)
        result = DjangoCharges().create(context, agreement_id, installment_id, self.key(request))
        return Response(
            result,
            status=200 if result["replayed"] else 201 if result["status"] == "PENDING" else 202,
        )


class ChargeView(PaymentView):
    @extend_schema(responses={200: ChargeResponse, **ERRORS}, parameters=HEADERS[1:])
    def get(self, request, charge_id):
        context = self.context(request)
        self.empty_query(request)
        return Response(DjangoCharges().get(context, charge_id))


class PaymentStatusView(PaymentView):
    @extend_schema(responses={200: PaymentStatusResponse, **ERRORS}, parameters=HEADERS[1:])
    def get(self, request, agreement_id):
        context = self.context(request)
        self.empty_query(request)
        with DjangoAgreementRepository().authenticated(context) as authenticated:
            scope = DjangoAgreementRepository.scope(authenticated)
            agreement = Agreement.objects.filter(id=agreement_id, **scope).first()
            if agreement is None:
                raise PaymentError("not_found", 404)
            initialize(agreement)
            states = list(
                InstallmentPaymentState.objects.filter(
                    tenant_id=agreement.tenant_id, agreement_id=agreement.id
                )
                .order_by("due_date", "installment_id")
                .values("installment_id", "status", "version", "paid_at")
            )
            consumer_event("payment.charge.read", authenticated.principal, agreement.id)
            return Response(
                {
                    "agreement_id": str(agreement.id),
                    "status": agreement.status,
                    "installments": states,
                }
            )
