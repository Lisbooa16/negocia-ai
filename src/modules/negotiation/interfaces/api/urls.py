from django.urls import path

from .views import CloseView, DetailView, EligibilityView, StartView

urlpatterns = [
    path("negotiations/<uuid:session_id>/eligibility/", EligibilityView.as_view()),
    path("debts/<uuid:debt_id>/negotiations/", StartView.as_view()),
    path("negotiations/<uuid:session_id>/", DetailView.as_view()),
    path("negotiations/<uuid:session_id>/close/", CloseView.as_view()),
]
