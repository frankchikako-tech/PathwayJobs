from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from rest_framework.authtoken.serializers import AuthTokenSerializer

from . import services
from .emails import send_verification_email
from .models import User


class EmailVerifiedAuthTokenSerializer(AuthTokenSerializer):
    """API login (see accounts/urls.py's `login` route) — the same extra
    check as the web login form's `EmailVerifiedAuthenticationForm`
    (accounts/forms.py), applied after DRF's own `AuthTokenSerializer`
    has already authenticated username+password, so a wrong password
    still fails with DRF's own "Unable to log in with provided
    credentials" rather than ever hinting at verification status for
    credentials that were wrong anyway."""

    def validate(self, attrs):
        attrs = super().validate(attrs)
        user = attrs["user"]
        if not user.email_verified and not user.is_staff:
            raise serializers.ValidationError(
                "Please verify your email address before logging in.",
                code="email_not_verified",
            )
        return attrs


class EmployerRegisterSerializer(serializers.ModelSerializer):
    """API employer registration — unchanged by Phase 4.2 (see
    ARCHITECTURE.md's "Student Registration & Username Generation"):
    still a client-supplied `username`, exactly as before that phase."""

    password = serializers.CharField(write_only=True, validators=[validate_password])

    class Meta:
        model = User
        fields = ["id", "username", "email", "password"]

    def create(self, validated_data):
        password = validated_data.pop("password")
        user = User(**validated_data, role=User.Role.EMPLOYER)
        user.set_password(password)
        user.save()
        send_verification_email(user)
        return user


class StudentRegisterSerializer(serializers.Serializer):
    """API student registration. Deliberately a plain `Serializer`, not a
    `ModelSerializer` — there is no `username` field anywhere on this
    serializer for a client to set: `services.create_student_user`
    (the same function the web form's `StudentRegistrationForm` calls)
    is the only thing that ever decides it. A client POSTing a `username`
    field anyway has it silently ignored, never read from
    `validated_data` at all — proven directly by
    `accounts/tests.py::test_student_api_registration_ignores_spoofed_username`."""

    first_name = serializers.CharField(max_length=150)
    middle_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, validators=[validate_password])

    def validate_email(self, email):
        if User.objects.filter(email=email).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return email

    def create(self, validated_data):
        return services.create_student_user(
            first_name=validated_data["first_name"].strip(),
            middle_name=validated_data.get("middle_name", "").strip(),
            last_name=validated_data["last_name"].strip(),
            email=validated_data["email"],
            password=validated_data["password"],
        )


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "email",
            "role",
            "first_name",
            "middle_name",
            "last_name",
            "email_verified",
        ]
        read_only_fields = fields
