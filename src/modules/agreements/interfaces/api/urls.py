from django.urls import path

from .listing import AgreementListView
from .views import AcceptView, AgreementView, ReceiptView, TermsView

urlpatterns = [
    path("agreements/", AgreementListView.as_view()),
    path(
        "negotiations/<uuid:session_id>/offers/<uuid:revision_id>/options/<uuid:option_id>/terms/",
        TermsView.as_view(),
    ),
    path("negotiations/<uuid:session_id>/accept/", AcceptView.as_view()),
    path("agreements/<uuid:agreement_id>/", AgreementView.as_view()),
    path("agreements/<uuid:agreement_id>/receipt/", ReceiptView.as_view()),
]
