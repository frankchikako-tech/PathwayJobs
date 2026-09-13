from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from .models import User


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, validators=[validate_password])

    # Registration may only ever create student or employer accounts.
    # Admin accounts are never self-service — creating one requires direct
    # server/database access (e.g. `manage.py createsuperuser` or an
    # existing admin acting through an admin-only endpoint), which keeps
    # the highest-privilege role off the public API surface entirely.
    role = serializers.ChoiceField(choices=[User.Role.STUDENT, User.Role.EMPLOYER])

    class Meta:
        model = User
        fields = ["id", "username", "email", "password", "role"]

    def create(self, validated_data):
        password = validated_data.pop("password")
        user = User(**validated_data)
        user.set_password(password)
        user.save()
        return user


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "email", "role"]
        read_only_fields = fields
