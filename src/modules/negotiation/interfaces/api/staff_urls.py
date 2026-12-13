from django.urls import path

from .history_views import StaffHistoryView

urlpatterns = [
    path("<uuid:tenant_id>/negotiations/<uuid:session_id>/history/", StaffHistoryView.as_view())
]
