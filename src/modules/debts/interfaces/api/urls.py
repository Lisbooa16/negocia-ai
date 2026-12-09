from django.urls import path

from .portfolio_views import PortfolioDetailView, PortfolioListView
from .views import CustomerDetailView, CustomerListView

urlpatterns = [
    path("<str:tenant_id>/portfolios/", PortfolioListView.as_view(), name="portfolio-list"),
    path(
        "<str:tenant_id>/portfolios/<str:portfolio_id>/",
        PortfolioDetailView.as_view(),
        name="portfolio-detail",
    ),
    path("<str:tenant_id>/customers/", CustomerListView.as_view(), name="customer-list"),
    path(
        "<str:tenant_id>/customers/<str:customer_id>/",
        CustomerDetailView.as_view(),
        name="customer-detail",
    ),
]
