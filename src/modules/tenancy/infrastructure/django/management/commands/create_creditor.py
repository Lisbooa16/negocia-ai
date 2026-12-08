from modules.tenancy.infrastructure.django.management.base import OperationalCommand


class Command(OperationalCommand):
    action = "create_creditor"
