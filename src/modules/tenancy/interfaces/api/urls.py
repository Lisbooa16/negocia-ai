from django.urls import path

from .views import CreditorDetailView, CreditorListView

urlpatterns = [
    path("<str:tenant_id>/creditors/", CreditorListView.as_view()),
    path("<str:tenant_id>/creditors/<str:creditor_id>/", CreditorDetailView.as_view()),
]
