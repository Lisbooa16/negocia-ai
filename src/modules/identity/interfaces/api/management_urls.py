from django.urls import path

from .management_views import InvitationCreateView, MembershipDetailView, MembershipListView

urlpatterns = [
    path("<uuid:tenant_id>/memberships/", MembershipListView.as_view(), name="membership-list"),
    path(
        "<uuid:tenant_id>/memberships/<uuid:membership_id>/",
        MembershipDetailView.as_view(),
        name="membership-detail",
    ),
    path("<uuid:tenant_id>/invitations/", InvitationCreateView.as_view(), name="invitation-create"),
]
