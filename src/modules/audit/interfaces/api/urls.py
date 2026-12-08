from django.urls import path

from .views import AuditListView

urlpatterns = [path("<str:tenant_id>/audit-events/", AuditListView.as_view(), name="audit-events")]
