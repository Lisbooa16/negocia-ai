from dataclasses import asdict
from uuid import UUID

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.response import Response

from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.interfaces.api.authentication import (
    ConsumerPermission,
    ConsumerSessionAuthentication,
)
from modules.consumer_access.interfaces.api.views import ERRORS, HEADERS, ConsumerView
from modules.negotiation.application.sessions import (
    CloseNegotiation,
    GetNegotiation,
    StartNegotiation,
)
from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository

from .serializers import (
    CloseRequest,
    CounterRequest,
    EligibilityResponse,
    HandoffResponse,
    InitialRequest,
    OfferResponse,
    RefreshRequest,
    SessionResponse,
)

KEY_HEADER = OpenApiParameter("Idempotency-Key", UUID, OpenApiParameter.HEADER, required=True)


def response(result):
    data = asdict(result.session)
    data.update(expired=result.expired, replayed=result.replayed)
    return SessionResponse(data).data


class NegotiationView(ConsumerView):
    authentication_classes = (ConsumerSessionAuthentication,)
    permission_classes = (ConsumerPermission,)
    audit_action = "negotiation.read"

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if request.method == "POST" and type(request.data) is not dict:
            raise NegotiationError("invalid_request", 400)

    def handle_exception(self, exc):
        from modules.debts.domain.exceptions import FinancialStateUnavailableError
        from modules.negotiation.domain.contracts import InvalidPricingError
        from modules.policy.domain.exceptions import PolicyStateUnavailableError

        if isinstance(
            exc, (FinancialStateUnavailableError, PolicyStateUnavailableError, InvalidPricingError)
        ):
            exc = NegotiationError("negotiation_state_unavailable", 503)
        if isinstance(exc, NegotiationError):
            exc = ConsumerAccessError(exc.code, exc.status)
        return super().handle_exception(exc)

    @staticmethod
    def key(request):
        value = request.headers.get("Idempotency-Key", "")
        if len(value) != 36:
            raise NegotiationError("invalid_idempotency_key", 400)
        try:
            return UUID(value)
        except ValueError:
            raise NegotiationError("invalid_idempotency_key", 400) from None

    @staticmethod
    def empty_query(request):
        if request.query_params:
            raise NegotiationError("invalid_query", 400)


class StartView(NegotiationView):
    audit_action = "negotiation.start"

    @extend_schema(
        request=None,
        responses={200: SessionResponse, **ERRORS, 409: ERRORS[400]},
        parameters=[KEY_HEADER, *HEADERS],
    )
    def post(self, request, debt_id):
        context = self.context(request)
        self.empty_query(request)
        if request.data != {}:
            raise NegotiationError("invalid_request", 400)
        return Response(
            response(
                StartNegotiation(DjangoSessionRepository()).execute(
                    context, debt_id, self.key(request)
                )
            )
        )


class DetailView(NegotiationView):
    @extend_schema(responses={200: SessionResponse, **ERRORS}, parameters=HEADERS[1:])
    def get(self, request, session_id):
        context = self.context(request)
        self.empty_query(request)
        return Response(
            response(GetNegotiation(DjangoSessionRepository()).execute(context, session_id))
        )


class CloseView(NegotiationView):
    audit_action = "negotiation.close"

    @extend_schema(
        request=CloseRequest,
        responses={200: SessionResponse, **ERRORS, 409: ERRORS[400]},
        parameters=[KEY_HEADER, *HEADERS],
    )
    def post(self, request, session_id):
        context = self.context(request)
        self.empty_query(request)
        if (
            set(request.data) != {"expected_session_version"}
            or type(request.data["expected_session_version"]) is not int
        ):
            raise NegotiationError("invalid_request", 400)
        serializer = CloseRequest(data=request.data)
        if not serializer.is_valid():
            raise NegotiationError("invalid_request", 400)
        result = CloseNegotiation(DjangoSessionRepository()).execute(
            context,
            session_id,
            serializer.validated_data["expected_session_version"],
            self.key(request),
        )
        return Response(response(result))


class EligibilityView(NegotiationView):
    audit_action = "negotiation.eligibility"

    @extend_schema(request=CloseRequest, responses={200: EligibilityResponse, **ERRORS})
    def post(self, request, session_id):
        from modules.negotiation.application.eligibility import (
            EligibilityReason,
            EvaluateEligibility,
        )
        from modules.negotiation.infrastructure.eligibility import DjangoEligibilityRepository

        context = self.context(request)
        self.empty_query(request)
        if (
            set(request.data) != {"expected_session_version"}
            or type(request.data["expected_session_version"]) is not int
        ):
            raise NegotiationError("invalid_request", 400)
        result = EvaluateEligibility(DjangoEligibilityRepository()).execute(
            context, session_id, request.data["expected_session_version"]
        )
        if result.reason is EligibilityReason.AGREEMENT_CHECK_UNAVAILABLE:
            raise NegotiationError("agreement_check_unavailable", 503)
        return Response(EligibilityResponse(result).data)


class InitialOfferView(NegotiationView):
    audit_action = "negotiation.offer.generate"

    @extend_schema(
        request=InitialRequest,
        responses={200: OfferResponse, **ERRORS, 409: ERRORS[400]},
        parameters=[KEY_HEADER, *HEADERS],
    )
    def post(self, request, session_id):
        from modules.negotiation.application.offers import (
            GenerateInitialCommand,
            GenerateInitialOffer,
        )
        from modules.negotiation.infrastructure.offers import DjangoOfferRepository

        context = self.context(request)
        self.empty_query(request)
        if (
            set(request.data) - {"expected_session_version", "first_payment_date"}
            or type(request.data.get("expected_session_version")) is not int
        ):
            raise NegotiationError("invalid_request", 400)
        serializer = InitialRequest(data=request.data)
        if not serializer.is_valid():
            raise NegotiationError("invalid_request", 400)
        result = GenerateInitialOffer(DjangoOfferRepository()).execute(
            context,
            GenerateInitialCommand(
                session_id,
                serializer.validated_data["expected_session_version"],
                self.key(request),
                serializer.validated_data.get("first_payment_date"),
            ),
        )
        return Response(OfferResponse(result).data)


class CurrentOfferView(NegotiationView):
    audit_action = "negotiation.offer.read"

    @extend_schema(responses={200: OfferResponse, **ERRORS}, parameters=HEADERS[1:])
    def get(self, request, session_id):
        from modules.negotiation.application.offers import GetCurrentOffer
        from modules.negotiation.infrastructure.offers import DjangoOfferRepository

        context = self.context(request)
        self.empty_query(request)
        return Response(
            OfferResponse(
                GetCurrentOffer(DjangoOfferRepository()).execute(context, session_id)
            ).data
        )


class CounterOfferView(NegotiationView):
    audit_action = "negotiation.offer.counter"

    @extend_schema(
        request=CounterRequest,
        responses={200: OfferResponse, **ERRORS, 409: ERRORS[400]},
        parameters=[KEY_HEADER, *HEADERS],
    )
    def post(self, request, session_id):
        from decimal import Decimal

        from modules.negotiation.application.counteroffers import (
            GenerateCounterCommand,
            GenerateCounterOffer,
        )
        from modules.negotiation.domain.counteroffers import CounterBudget
        from modules.negotiation.infrastructure.offers import DjangoOfferRepository

        from .serializers import CounterRequest

        context = self.context(request)
        self.empty_query(request)
        allowed = {
            "expected_session_version",
            "expected_offer_revision",
            "monthly_budget",
            "down_payment_budget",
            "first_payment_date",
        }
        if (
            set(request.data) - allowed
            or type(request.data.get("expected_session_version")) is not int
        ):
            raise NegotiationError("invalid_request", 400)
        serializer = CounterRequest(data=request.data)
        if not serializer.is_valid():
            raise NegotiationError("invalid_request", 400)
        data = serializer.validated_data
        command = GenerateCounterCommand(
            session_id,
            data["expected_session_version"],
            data["expected_offer_revision"],
            self.key(request),
            CounterBudget(Decimal(data["monthly_budget"]), Decimal(data["down_payment_budget"])),
            data.get("first_payment_date"),
        )
        return Response(
            OfferResponse(
                GenerateCounterOffer(DjangoOfferRepository()).execute(context, command)
            ).data
        )


class HandoffView(NegotiationView):
    audit_action = "negotiation.handoff"

    @extend_schema(
        request=CloseRequest,
        responses={200: HandoffResponse, **ERRORS, 409: ERRORS[400]},
        parameters=[KEY_HEADER, *HEADERS],
    )
    def post(self, request, session_id):
        from modules.negotiation.application.counteroffers import RequestHandoff
        from modules.negotiation.infrastructure.offers import DjangoOfferRepository

        context = self.context(request)
        self.empty_query(request)
        if (
            set(request.data) != {"expected_session_version"}
            or type(request.data["expected_session_version"]) is not int
        ):
            raise NegotiationError("invalid_request", 400)
        return Response(
            RequestHandoff(DjangoOfferRepository()).execute(
                context, session_id, request.data["expected_session_version"], self.key(request)
            )
        )


class RefreshOfferView(NegotiationView):
    audit_action = "negotiation.offer.generate"

    @extend_schema(
        request=RefreshRequest,
        responses={200: OfferResponse, **ERRORS, 409: ERRORS[400]},
        parameters=[KEY_HEADER, *HEADERS],
    )
    def post(self, request, session_id):
        from modules.negotiation.application.offer_lifecycle import (
            RefreshOffer,
            RefreshOfferCommand,
        )
        from modules.negotiation.infrastructure.offers import DjangoOfferRepository

        context = self.context(request)
        self.empty_query(request)
        if (
            set(request.data)
            - {"expected_session_version", "expected_offer_revision", "first_payment_date"}
            or type(request.data.get("expected_session_version")) is not int
        ):
            raise NegotiationError("invalid_request", 400)
        serializer = RefreshRequest(data=request.data)
        if not serializer.is_valid():
            raise NegotiationError("invalid_request", 400)
        data = serializer.validated_data
        command = RefreshOfferCommand(
            session_id,
            data["expected_session_version"],
            data["expected_offer_revision"],
            self.key(request),
            data.get("first_payment_date"),
        )
        return Response(
            OfferResponse(RefreshOffer(DjangoOfferRepository()).execute(context, command)).data
        )
