import os

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from opportunities.models import Opportunity

from .storage import protected_storage

ALLOWED_RESUME_EXTENSIONS = {".pdf", ".doc", ".docx"}
MAX_RESUME_SIZE_BYTES = 5 * 1024 * 1024  # 5MB

# The first few bytes of each allowed format are a well-known, stable
# signature — checked below in addition to the extension, since the
# extension alone is entirely client-controlled (an uploader can rename
# any file, including an executable or an HTML file, to end in ".pdf").
# DOCX is a ZIP archive (OOXML); legacy DOC is an OLE2 compound file —
# both formats' own signatures, not something invented for this project.
_PDF_SIGNATURE = b"%PDF-"
_DOCX_SIGNATURE = b"PK\x03\x04"
_DOC_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_SIGNATURES_BY_EXTENSION = {
    ".pdf": (_PDF_SIGNATURE,),
    ".docx": (_DOCX_SIGNATURE,),
    ".doc": (_DOC_SIGNATURE,),
}


def validate_resume_file(uploaded_file):
    ext = os.path.splitext(uploaded_file.name)[1].lower()
    if ext not in ALLOWED_RESUME_EXTENSIONS:
        raise ValidationError(
            f"Unsupported file type '{ext}'. Upload a PDF or Word document (.pdf, .doc, .docx)."
        )
    if uploaded_file.size > MAX_RESUME_SIZE_BYTES:
        raise ValidationError("Resume file is too large — the limit is 5MB.")

    header = uploaded_file.read(8)
    uploaded_file.seek(0)
    if not any(header.startswith(sig) for sig in _SIGNATURES_BY_EXTENSION[ext]):
        raise ValidationError(
            f"This doesn't look like a valid {ext} file — its content doesn't match "
            "that file type. Make sure it wasn't renamed from something else."
        )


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


class JobOffer(models.Model):
    """A structured, employer-issued offer on a specific application —
    Phase 3.7. Deliberately a child of `Application`, not a second
    student/employer/opportunity relationship: everything about *who* is
    reached through `application`. Compensation fields mirror
    `Opportunity`'s own (currency as a free ISO-4217 CharField, not a
    second currency system; `compensation_period` reuses
    `Opportunity.PayPeriod` directly) rather than inventing a parallel
    convention. See applications/services.py for the state machine and
    ARCHITECTURE.md's "Hiring Workflow" for the full design rationale —
    in particular why `HIRED` is reachable only through
    `services.accept_offer`, never a general employer pipeline action."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        WITHDRAWN = "withdrawn", "Withdrawn"
        EXPIRED = "expired", "Expired"

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="offers")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)

    offered_title = models.CharField(max_length=200)
    compensation_amount = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    compensation_currency = models.CharField(
        max_length=3, blank=True, help_text="ISO 4217 code, e.g. USD, NGN, EUR"
    )
    compensation_period = models.CharField(
        max_length=10, choices=Opportunity.PayPeriod.choices, blank=True
    )
    start_date = models.DateField(null=True, blank=True)
    expiration_date = models.DateField(null=True, blank=True)
    message = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # At most one PENDING offer per application at a time — the
            # real duplicate guard, same partial-UniqueConstraint pattern
            # verification.EvidenceVerification (Phase 3.1) and
            # engagement.CandidateInterest/OpportunityInvitation (Phase
            # 3.6) already established. A withdrawn/declined/expired
            # offer never blocks a new one once the old one is inactive.
            models.UniqueConstraint(
                fields=["application"],
                condition=models.Q(status="pending"),
                name="unique_pending_offer_per_application",
            )
        ]
        indexes = [
            models.Index(fields=["application", "status"]),
        ]

    def __str__(self):
        return f"Offer for {self.application_id} ({self.status})"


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
