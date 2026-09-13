from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    class Role(models.TextChoices):
        STUDENT = "student", "Student"
        EMPLOYER = "employer", "Employer"
        ADMIN = "admin", "Admin"

    role = models.CharField(max_length=20, choices=Role.choices)
    email = models.EmailField(unique=True)

    REQUIRED_FIELDS = ["email"]

    def is_student_role(self):
        return self.role == self.Role.STUDENT

    def is_employer_role(self):
        return self.role == self.Role.EMPLOYER

    def is_admin_role(self):
        return self.role == self.Role.ADMIN
