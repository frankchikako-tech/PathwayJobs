from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    class Role(models.TextChoices):
        STUDENT = "student", "Student"
        EMPLOYER = "employer", "Employer"
        ADMIN = "admin", "Admin"

    role = models.CharField(max_length=20, choices=Role.choices)
    email = models.EmailField(unique=True)
    # `first_name`/`last_name` already exist on `AbstractUser` — only the
    # middle name needed a new column. Optional (many people don't have
    # one, and existing pre-Phase-4.2 accounts of every role have it
    # blank) — see accounts/services.py for where it's used to generate a
    # student's username at registration.
    middle_name = models.CharField(max_length=150, blank=True)

    REQUIRED_FIELDS = ["email"]

    @property
    def full_name(self):
        """First + middle + last, skipping any that are blank — the one
        place this join happens, so display code never re-implements it
        slightly differently. Falls back to the username for accounts
        that have no name on file (every account created before this
        field existed, and any employer account, which this phase
        deliberately left unchanged — see ARCHITECTURE.md)."""
        parts = [self.first_name, self.middle_name, self.last_name]
        name = " ".join(p for p in parts if p)
        return name or self.username

    def is_student_role(self):
        return self.role == self.Role.STUDENT

    def is_employer_role(self):
        return self.role == self.Role.EMPLOYER

    def is_admin_role(self):
        return self.role == self.Role.ADMIN
