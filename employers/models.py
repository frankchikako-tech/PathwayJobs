from django.conf import settings
from django.db import models


class Employer(models.Model):
    class VerificationStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        VERIFIED = "verified", "Verified"
        REJECTED = "rejected", "Rejected"
        SUSPENDED = "suspended", "Suspended"

    class CompanySize(models.TextChoices):
        MICRO = "1-10", "1-10 employees"
        SMALL = "11-50", "11-50 employees"
        MEDIUM = "51-200", "51-200 employees"
        LARGE = "201-1000", "201-1000 employees"
        ENTERPRISE = "1000+", "1000+ employees"

    class WorkMode(models.TextChoices):
        REMOTE = "remote", "Remote"
        HYBRID = "hybrid", "Hybrid"
        ONSITE = "onsite", "On-site"

    owner = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="employer_profile",
    )
    name = models.CharField(max_length=255)
    logo = models.ImageField(upload_to="employer_logos/", blank=True, null=True)
    description = models.TextField(blank=True)
    website = models.URLField(blank=True)
    industry = models.CharField(max_length=100, blank=True)
    company_size = models.CharField(max_length=20, choices=CompanySize.choices, blank=True)
    location = models.CharField(max_length=255, blank=True)
    work_mode = models.CharField(max_length=20, choices=WorkMode.choices, blank=True)
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=30, blank=True)

    verification_status = models.CharField(
        max_length=20,
        choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="verified_employers",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["verification_status"])]

    def __str__(self):
        return self.name

    @property
    def is_verified(self):
        return self.verification_status == self.VerificationStatus.VERIFIED

    @property
    def is_suspended(self):
        return self.verification_status == self.VerificationStatus.SUSPENDED

    def can_post_opportunities(self):
        """Only verified employers may post. Enforced again at the
        opportunities-app layer once that app exists — this method is the
        single source of truth both layers should call."""
        return self.verification_status == self.VerificationStatus.VERIFIED

    # Fields that count toward profile completeness, beyond `name` (which is
    # always required and therefore always counts). Deterministic and
    # side-effect-free so it's cheap to compute on every dashboard load and
    # trivial to unit test.
    COMPLETENESS_FIELDS = (
        "description",
        "logo",
        "website",
        "industry",
        "company_size",
        "location",
        "work_mode",
        "contact_email",
        "contact_phone",
    )

    def profile_completeness(self):
        total = len(self.COMPLETENESS_FIELDS) + 1
        filled = 1  # `name` is required, so it always counts.
        for field_name in self.COMPLETENESS_FIELDS:
            if getattr(self, field_name):
                filled += 1
        return round((filled / total) * 100)

    STATUS_MESSAGES = {
        VerificationStatus.PENDING: "Your company verification is currently under review.",
        VerificationStatus.VERIFIED: "Your company is verified and ready to recruit.",
        VerificationStatus.REJECTED: (
            "Your verification was not approved. Contact support for details."
        ),
        VerificationStatus.SUSPENDED: "Your employer account is currently restricted.",
    }

    @property
    def status_message(self):
        return self.STATUS_MESSAGES[self.verification_status]
