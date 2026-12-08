from modules.tenancy.infrastructure.django.management.base import OperationalCommand


class Command(OperationalCommand):
    help = "Administrative tenant-scoped read, including suspended tenants; requires environment access"
    action = "list_creditors"
