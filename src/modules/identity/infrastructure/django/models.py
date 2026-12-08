from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """Persistence model for identity; business authentication belongs to NEG-2."""
