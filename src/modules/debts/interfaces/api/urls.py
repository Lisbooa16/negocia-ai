from django.urls import path

from .balance_views import BalanceUpdateView, BalanceVersionListView
from .contract_views import ContractDetailView, ContractListView
from .debt_views import DebtDetailView, DebtListView
from .import_views import ImportDetailView, ImportView
from .portfolio_views import PortfolioDetailView, PortfolioListView
from .views import CustomerDetailView, CustomerListView

urlpatterns = [
    path(
        "<str:tenant_id>/portfolios/<str:portfolio_id>/imports/",
        ImportView.as_view(),
        name="portfolio-import",
    ),
    path(
        "<str:tenant_id>/portfolios/<str:portfolio_id>/imports/<str:batch_id>/",
        ImportDetailView.as_view(),
        name="portfolio-import-detail",
    ),
    path(
        "<str:tenant_id>/debts/<str:debt_id>/balance-updates/",
        BalanceUpdateView.as_view(),
        name="debt-balance-update",
    ),
    path(
        "<str:tenant_id>/debts/<str:debt_id>/balance-versions/",
        BalanceVersionListView.as_view(),
        name="debt-balance-versions",
    ),
    path("<str:tenant_id>/contracts/", ContractListView.as_view(), name="contract-list"),
    path(
        "<str:tenant_id>/contracts/<str:contract_id>/",
        ContractDetailView.as_view(),
        name="contract-detail",
    ),
    path("<str:tenant_id>/debts/", DebtListView.as_view(), name="debt-list"),
    path("<str:tenant_id>/debts/<str:debt_id>/", DebtDetailView.as_view(), name="debt-detail"),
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
