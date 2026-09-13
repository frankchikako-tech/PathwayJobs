from rest_framework import serializers

from .models import Employer


class EmployerSerializer(serializers.ModelSerializer):
    verified_by_username = serializers.CharField(
        source="verified_by.username", read_only=True, default=None
    )

    class Meta:
        model = Employer
        fields = [
            "id",
            "name",
            "logo",
            "description",
            "website",
            "industry",
            "company_size",
            "location",
            "work_mode",
            "contact_email",
            "contact_phone",
            "verification_status",
            "verified_at",
            "verified_by_username",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "verification_status",
            "verified_at",
            "verified_by_username",
            "created_at",
            "updated_at",
        ]
