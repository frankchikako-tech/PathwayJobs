from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class EvidenceVerification(models.Model):
    """An explicit, auditable record that someone took a real action to
    raise a specific piece of evidence's trust level above the automatic
    baseline every graded/completed/submitted record already carries for
    free. This is never the *only* way a card shows "platform recorded" —
    that classification is derived directly from the source object's own
    state (AssessmentAttempt.graded_at, ExperienceParticipation.status,
    TaskSubmission.is_submitted) and is never backed by a row here,
    because a row that would be 100% redundant with data that already
    exists — true for every single graded/completed/submitted record,
    with no discrete act behind it — would fail the "smallest
    architecture" test the Phase 3.1 brief itself sets. See
    ARCHITECTURE.md's "Evidence Verification" section for the full
    reasoning, and `Level.PLATFORM_RECORDED`'s docstring below for why the
    value stays in the enum anyway.

    Exactly one of the five nullable source FKs is populated on any given
    row, matching `source_type` — enforced in `clean()` and, in practice,
    only ever written through `verification.services` (this model's only
    legitimate write path, mirroring every other state-machine model in
    this codebase: Employer, ExperienceEvaluation, etc.), not a database
    CHECK constraint, to avoid raw/backend-specific SQL (see
    pathwayjobs/settings.py's "no raw/Postgres-specific SQL" convention).

    Explicit FKs rather than a `GenericForeignKey`: this codebase never
    uses `django.contrib.contenttypes` for application data, and a GFK
    would trade away real referential integrity, `on_delete` cascade
    behavior, and `select_related` support for a flexibility this fixed,
    small set of five source types doesn't need — see ARCHITECTURE.md for
    the full comparison against the alternatives considered.
    """

    class SourceType(models.TextChoices):
        ASSESSMENT_ATTEMPT = "assessment_attempt", "Assessment Attempt"
        EXPERIENCE_PARTICIPATION = "experience_participation", "Experience Participation"
        TASK_SUBMISSION = "task_submission", "Task Submission"
        EXPERIENCE_EVALUATION = "experience_evaluation", "Experience Evaluation"
        CERTIFICATION = "certification", "Certification"

    class Level(models.TextChoices):
        # Never produced by verification.services — see the model
        # docstring above. Kept as a defined choice so a future evidence
        # type that *isn't* automatically derivable from its own state has
        # an agreed-upon value to write, without a schema change.
        PLATFORM_RECORDED = "platform_recorded", "Platform recorded"
        EMPLOYER_CONFIRMED = "employer_confirmed", "Employer confirmed"
        INDEPENDENTLY_VERIFIED = "independently_verified", "Independently verified"

    class Method(models.TextChoices):
        EMPLOYER_CONFIRMATION = "employer_confirmation", "Employer confirmation"
        MANUAL_DOCUMENT_REVIEW = "manual_document_review", "Manual document review"
        # Reserved, not implemented — see
        # verification/services.py::IMPLEMENTED_INDEPENDENT_METHODS. Never
        # selectable through any view/API in this phase; the values exist
        # only so the schema doesn't need to change the day a real
        # integration is built (see the Phase 3.1 brief's explicit
        # instruction not to pretend one exists yet).
        ISSUER_CONFIRMATION = "issuer_confirmation", "Issuer confirmation"
        EXTERNAL_SOURCE = "external_source", "External source"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        REVOKED = "revoked", "Revoked"

    source_type = models.CharField(max_length=30, choices=SourceType.choices)

    # Exactly one of these five is ever non-null on a given row — see the
    # class docstring for why this shape was chosen over a
    # GenericForeignKey.
    assessment_attempt = models.ForeignKey(
        "assessments.AssessmentAttempt",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="verifications",
    )
    experience_participation = models.ForeignKey(
        "experiences.ExperienceParticipation",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="verifications",
    )
    task_submission = models.ForeignKey(
        "experiences.TaskSubmission",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="verifications",
    )
    experience_evaluation = models.ForeignKey(
        "experiences.ExperienceEvaluation",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="verifications",
    )
    # PROTECT, not CASCADE: a student can delete their own Certification
    # (students/web_views.py::SectionDeleteView) — silently cascading a
    # verification record's audit trail away the moment its source
    # disappears would violate the "no silent data deletion" requirement.
    # PROTECT blocks that delete instead (with a friendly message — see
    # SectionDeleteView) for *any* referencing row, active or revoked —
    # once a certification has verification history at all, it stays
    # undeletable forever, the smallest rule that fully avoids ever
    # orphaning or destroying that history, without inventing a
    # soft-delete system. None of the other four source models is ever
    # deleted by any existing code path in this project (confirmed by
    # inspection), so CASCADE is the honest, simplest choice for those.
    certification = models.ForeignKey(
        "students.Certification",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="verifications",
    )

    level = models.CharField(max_length=30, choices=Level.choices)
    method = models.CharField(max_length=30, choices=Method.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)

    # Same SET_NULL tradeoff this codebase already accepted for
    # Employer.verified_by — the record's own text (level/method/notes)
    # remains the audit trail even if the verifying account is later gone.
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="verifications_performed",
    )
    verified_at = models.DateTimeField(auto_now_add=True)
    # Free-text reasoning behind the verification — staff-only, never
    # serialized to a student/employer/public viewer. See
    # verification/serializers.py.
    notes = models.TextField(blank=True, max_length=2000)

    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="verifications_revoked",
    )
    revocation_reason = models.TextField(blank=True, max_length=2000)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    SOURCE_FIELDS = {
        SourceType.ASSESSMENT_ATTEMPT: "assessment_attempt",
        SourceType.EXPERIENCE_PARTICIPATION: "experience_participation",
        SourceType.TASK_SUBMISSION: "task_submission",
        SourceType.EXPERIENCE_EVALUATION: "experience_evaluation",
        SourceType.CERTIFICATION: "certification",
    }

    class Meta:
        ordering = ["-verified_at"]
        constraints = [
            # One *active* verification per (source, level) — the
            # database-level backstop against a concurrent double-confirm
            # or double-verify, same IntegrityError-catching pattern as
            # applications.Application's own unique constraint. NULL is
            # never equal to NULL under either backend this project
            # targets (SQLite, Postgres), so a row's four other,
            # always-null source FKs never collide with each other here —
            # only two rows that share the *same* populated FK do.
            models.UniqueConstraint(
                fields=["assessment_attempt", "level"],
                # A literal "active" rather than `Status.ACTIVE`: Meta's
                # class body executes before `EvidenceVerification` (and
                # its nested `Status`) exists, so only module/outer names
                # are reachable here — the class body of a nested class is
                # not a closure over the enclosing class's own namespace.
                condition=models.Q(status="active"),
                name="unique_active_verification_assessment_attempt_level",
            ),
            models.UniqueConstraint(
                fields=["experience_participation", "level"],
                # A literal "active" rather than `Status.ACTIVE`: Meta's
                # class body executes before `EvidenceVerification` (and
                # its nested `Status`) exists, so only module/outer names
                # are reachable here — the class body of a nested class is
                # not a closure over the enclosing class's own namespace.
                condition=models.Q(status="active"),
                name="unique_active_verification_experience_participation_level",
            ),
            models.UniqueConstraint(
                fields=["task_submission", "level"],
                # A literal "active" rather than `Status.ACTIVE`: Meta's
                # class body executes before `EvidenceVerification` (and
                # its nested `Status`) exists, so only module/outer names
                # are reachable here — the class body of a nested class is
                # not a closure over the enclosing class's own namespace.
                condition=models.Q(status="active"),
                name="unique_active_verification_task_submission_level",
            ),
            models.UniqueConstraint(
                fields=["experience_evaluation", "level"],
                # A literal "active" rather than `Status.ACTIVE`: Meta's
                # class body executes before `EvidenceVerification` (and
                # its nested `Status`) exists, so only module/outer names
                # are reachable here — the class body of a nested class is
                # not a closure over the enclosing class's own namespace.
                condition=models.Q(status="active"),
                name="unique_active_verification_experience_evaluation_level",
            ),
            models.UniqueConstraint(
                fields=["certification", "level"],
                # A literal "active" rather than `Status.ACTIVE`: Meta's
                # class body executes before `EvidenceVerification` (and
                # its nested `Status`) exists, so only module/outer names
                # are reachable here — the class body of a nested class is
                # not a closure over the enclosing class's own namespace.
                condition=models.Q(status="active"),
                name="unique_active_verification_certification_level",
            ),
        ]
        indexes = [models.Index(fields=["source_type", "status"])]

    def __str__(self):
        return f"{self.get_level_display()} ({self.status}) on {self.source_type}#{self.source_id}"

    @property
    def source_id(self):
        return getattr(self, f"{self.SOURCE_FIELDS[self.source_type]}_id")

    @property
    def source(self):
        return getattr(self, self.SOURCE_FIELDS[self.source_type])

    def clean(self):
        super().clean()
        field_name = self.SOURCE_FIELDS.get(self.source_type)
        if field_name is None:
            raise ValidationError({"source_type": "Unknown source type."})
        populated = [
            name for name in self.SOURCE_FIELDS.values() if getattr(self, f"{name}_id", None)
        ]
        if populated != [field_name]:
            raise ValidationError("Exactly one source reference must be set, matching source_type.")
