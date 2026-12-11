from django.urls import path

from .views import (
    PolicyDetailView,
    PolicyListView,
    PolicyStatusView,
    VersionDetailView,
    VersionListView,
    VersionPublishView,
)

urlpatterns = [
    path(
        "<str:tenant_id>/policies/<str:policy_id>/versions/",
        VersionListView.as_view(),
        name="policy-version-list",
    ),
    path(
        "<str:tenant_id>/policies/<str:policy_id>/versions/<str:version_id>/",
        VersionDetailView.as_view(),
        name="policy-version-detail",
    ),
    path(
        "<str:tenant_id>/policies/<str:policy_id>/versions/<str:version_id>/publish/",
        VersionPublishView.as_view(),
        name="policy-version-publish",
    ),
    path(
        "<str:tenant_id>/policies/<str:policy_id>/status/",
        PolicyStatusView.as_view(),
        name="policy-status",
    ),
    path("<str:tenant_id>/policies/", PolicyListView.as_view(), name="policy-list"),
    path(
        "<str:tenant_id>/policies/<str:policy_id>/",
        PolicyDetailView.as_view(),
        name="policy-detail",
    ),
]
