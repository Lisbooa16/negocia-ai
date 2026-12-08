from modules.tenancy.infrastructure.django.management.base import OperationalCommand


class Command(OperationalCommand):
    action = "change_tenant_status"
