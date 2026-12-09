from django.urls import path

from .views import CustomerDetailView, CustomerListView

urlpatterns = [
    path("<str:tenant_id>/customers/", CustomerListView.as_view(), name="customer-list"),
    path(
        "<str:tenant_id>/customers/<str:customer_id>/",
        CustomerDetailView.as_view(),
        name="customer-detail",
    ),
]
