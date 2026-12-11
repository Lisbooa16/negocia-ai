from django.urls import path

from .views import PolicyDetailView, PolicyListView

urlpatterns = [
    path("<str:tenant_id>/policies/", PolicyListView.as_view(), name="policy-list"),
    path(
        "<str:tenant_id>/policies/<str:policy_id>/",
        PolicyDetailView.as_view(),
        name="policy-detail",
    ),
]
