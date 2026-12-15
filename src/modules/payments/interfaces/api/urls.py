from django.urls import path

from .current_charges import CurrentChargesView
from .views import ChargeView, CreateChargeView, PaymentStatusView

urlpatterns = [
    path("agreements/<uuid:agreement_id>/charges/current/", CurrentChargesView.as_view()),
    path(
        "agreements/<uuid:agreement_id>/installments/<uuid:installment_id>/charges/",
        CreateChargeView.as_view(),
        name="payment-charge-create",
    ),
    path("payments/charges/<uuid:charge_id>/", ChargeView.as_view(), name="payment-charge"),
    path(
        "agreements/<uuid:agreement_id>/payment-status/",
        PaymentStatusView.as_view(),
        name="payment-status",
    ),
]
