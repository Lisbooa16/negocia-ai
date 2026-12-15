from django.urls import path

from .management_views import InvitationAcceptView
from .views import ContextView, CsrfView, LoginView, LogoutView, MeView

urlpatterns = [
    path("context/", ContextView.as_view()),
    path("invitations/accept/", InvitationAcceptView.as_view(), name="invitation-accept"),
    path("csrf/", CsrfView.as_view()),
    path("login/", LoginView.as_view()),
    path("logout/", LogoutView.as_view()),
    path("me/", MeView.as_view()),
]
