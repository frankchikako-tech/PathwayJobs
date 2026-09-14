import os

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from opportunities.models import Opportunity

from .storage import protected_storage

ALLOWED_RESUME_EXTENSIONS = {".pdf", ".doc", ".docx"}
MAX_RESUME_SIZE_BYTES = 5 * 1024 * 1024  # 5MB


def validate_resume_file(uploaded_file):
    ext = os.path.splitext(uploaded_file.name)[1].lower()
    if ext not in ALLOWED_RESUME_EXTENSIONS:
        raise ValidationError(
            f"Unsupported file type '{ext}'. Upload a PDF or Word document (.pdf, .doc, .docx)."
        )
    if uploaded_file.size > MAX_RESUME_SIZE_BYTES:
        raise ValidationError("Resume file is too large — the limit is 5MB.")


class Application(models.Model):
    class Status(models.TextChoices):
        APPLIED = "applied", "Applied"
        UNDER_REVIEW = "under_review", "Under Review"
        SHORTLISTED = "shortlisted", "Shortlisted"
        INTERVIEW = "interview", "Interview"
        OFFER = "offer", "Offer"
        HIRED = "hired", "Hired"
        REJECTED = "rejected", "Rejected"
        WITHDRAWN = "withdrawn", "Withdrawn"

    opportunity = models.ForeignKey(
        Opportunity, on_delete=models.CASCADE, related_name="applications"
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="applications"
    )

    cover_letter = models.TextField()
    resume = models.FileField(
        upload_to="resumes/%Y/%m/",
        storage=protected_storage,
        blank=True,
        null=True,
        validators=[validate_resume_file],
    )

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.APPLIED)

    submitted_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-submitted_at"]
        indexes = [
            models.Index(fields=["status"]),
            models.Index(fields=["submitted_at"]),
        ]
        constraints = [
            # The database-level backstop against duplicate/race-condition
            # applications — see applications/services.py::create_application,
            # which relies on this raising IntegrityError under a concurrent
            # double-submit rather than trusting an application-level
            # "does one already exist" check alone. One application per
            # student per opportunity, for the life of that opportunity —
            # a withdrawn application is not currently re-appliable; see
            # ARCHITECTURE.md for that tradeoff.
            models.UniqueConstraint(
                fields=["opportunity", "student"], name="unique_application_per_student_opportunity"
            )
        ]

    def __str__(self):
        return f"{self.student} -> {self.opportunity} ({self.status})"


class ApplicationNote(models.Model):
    """Private, employer-internal commentary on an application. Never
    serialized or rendered anywhere a student can see it — see
    applications/web_views.py and applications/serializers.py, neither of
    which exposes this model on any student-facing path."""

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="notes")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Note on {self.application_id} by {self.author_id}"
