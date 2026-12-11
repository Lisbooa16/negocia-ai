from django.urls import path

from .history_views import ConsumerHistoryView
from .views import (
    CloseView,
    CounterOfferView,
    CurrentOfferView,
    DetailView,
    EligibilityView,
    HandoffView,
    InitialOfferView,
    RefreshOfferView,
    StartView,
)

urlpatterns = [
    path("negotiations/<uuid:session_id>/history/", ConsumerHistoryView.as_view()),
    path("negotiations/<uuid:session_id>/offers/refresh/", RefreshOfferView.as_view()),
    path("negotiations/<uuid:session_id>/offers/counter/", CounterOfferView.as_view()),
    path("negotiations/<uuid:session_id>/handoff/", HandoffView.as_view()),
    path("negotiations/<uuid:session_id>/offers/initial/", InitialOfferView.as_view()),
    path("negotiations/<uuid:session_id>/offers/current/", CurrentOfferView.as_view()),
    path("negotiations/<uuid:session_id>/eligibility/", EligibilityView.as_view()),
    path("debts/<uuid:debt_id>/negotiations/", StartView.as_view()),
    path("negotiations/<uuid:session_id>/", DetailView.as_view()),
    path("negotiations/<uuid:session_id>/close/", CloseView.as_view()),
]
