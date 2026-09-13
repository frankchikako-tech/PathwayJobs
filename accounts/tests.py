import pytest
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import User
from core.factories import StudentFactory


@pytest.mark.django_db
class TestRegistration:
    def test_student_can_register(self):
        client = APIClient()
        response = client.post(
            reverse("register"),
            {
                "username": "student1",
                "email": "student1@example.com",
                "password": "a-strong-password-1",
                "role": "student",
            },
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["user"]["role"] == "student"
        assert "token" in response.data
        assert User.objects.filter(username="student1").exists()

    def test_employer_can_register(self):
        client = APIClient()
        response = client.post(
            reverse("register"),
            {
                "username": "employer1",
                "email": "employer1@example.com",
                "password": "a-strong-password-1",
                "role": "employer",
            },
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["user"]["role"] == "employer"

    def test_cannot_register_as_admin(self):
        """Admin is not a selectable role on public registration — this
        keeps the highest-privilege role off the self-service API entirely."""
        client = APIClient()
        response = client.post(
            reverse("register"),
            {
                "username": "wannabe-admin",
                "email": "wannabe@example.com",
                "password": "a-strong-password-1",
                "role": "admin",
            },
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not User.objects.filter(username="wannabe-admin").exists()

    def test_weak_password_rejected(self):
        client = APIClient()
        response = client.post(
            reverse("register"),
            {
                "username": "weakpass",
                "email": "weak@example.com",
                "password": "123",
                "role": "student",
            },
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not User.objects.filter(username="weakpass").exists()

    def test_duplicate_email_rejected(self):
        client = APIClient()
        StudentFactory(email="dupe@example.com")
        response = client.post(
            reverse("register"),
            {
                "username": "someoneelse",
                "email": "dupe@example.com",
                "password": "a-strong-password-1",
                "role": "student",
            },
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
class TestMeEndpoint:
    def test_unauthenticated_cannot_access_me(self):
        client = APIClient()
        response = client.get(reverse("me"))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_authenticated_user_sees_own_data(self):
        user = StudentFactory(username="looked-up-user")
        client = APIClient()
        client.force_authenticate(user=user)
        response = client.get(reverse("me"))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["username"] == "looked-up-user"
        assert response.data["role"] == "student"
