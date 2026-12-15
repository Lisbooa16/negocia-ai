from django.urls import path

from .session import SessionView
from .views import CsrfView, DebtDetailView, DebtListView, ExchangeView, LogoutView

urlpatterns = [
    path("auth/session/", SessionView.as_view()),
    path("auth/csrf/", CsrfView.as_view()),
    path("auth/exchange/", ExchangeView.as_view()),
    path("auth/logout/", LogoutView.as_view()),
    path("debts/", DebtListView.as_view()),
    path("debts/<uuid:debt_id>/", DebtDetailView.as_view()),
]
