from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.response import Response

from modules.agreements.infrastructure.django.models import Agreement
from modules.agreements.infrastructure.repository import DjangoAgreementRepository
from modules.consumer_access.infrastructure.store import consumer_event
from modules.consumer_access.interfaces.api.views import ERRORS, HEADERS
from modules.payments.domain.contracts import PaymentError
from modules.payments.infrastructure.django.models import PaymentCharge

from .views import PaymentView


class CurrentChargeReference(serializers.Serializer):
    id = serializers.UUIDField()
    installment_id = serializers.UUIDField()
    status = serializers.CharField()


class CurrentChargesView(PaymentView):
    @extend_schema(
        responses={200: CurrentChargeReference(many=True), **ERRORS}, parameters=HEADERS[1:]
    )
    def get(self, request, agreement_id):
        context = self.context(request)
        self.empty_query(request)
        repository = DjangoAgreementRepository()
        with repository.authenticated(context) as authenticated:
            agreement = Agreement.objects.filter(
                id=agreement_id, **repository.scope(authenticated)
            ).first()
            if agreement is None:
                raise PaymentError("not_found", 404)
            # One blocking charge per immutable obligation, at most 25 obligations.
            rows = list(
                PaymentCharge.objects.filter(
                    tenant_id=agreement.tenant_id,
                    customer_id=agreement.customer_id,
                    agreement_id=agreement.id,
                    blocking=True,
                )
                .order_by("installment_id")
                .values("id", "installment_id", "status")[:26]
            )
            if len(rows) > 25:
                raise PaymentError("payment_state_unavailable", 503)
            consumer_event("payment.charge.read", authenticated.principal, agreement.id)
            return Response(CurrentChargeReference(rows, many=True).data)
