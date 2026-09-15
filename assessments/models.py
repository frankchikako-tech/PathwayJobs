from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models

from applications.models import Application
from opportunities.models import Opportunity, Skill


class Assessment(models.Model):
    """An optional skill-demonstration attached to an opportunity. One
    opportunity has at most one assessment — not a list of assessments —
    which keeps "does this opportunity have an assessment" a simple
    `getattr(opportunity, "assessment", None)` check everywhere it's
    needed (opportunity detail, apply flow, employer management).

    Deliberately has no time-limit field. A reliable server-side time
    limit (one that can't be defeated by simply not submitting, and that
    still produces a fair experience if a request is delayed) adds real
    complexity for a feature this phase explicitly permits deferring —
    see the Phase 2.7 brief's own guidance not to build "unreliable
    security theater." Documented as a future extension point in
    ARCHITECTURE.md.
    """

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    opportunity = models.OneToOneField(
        Opportunity, on_delete=models.CASCADE, related_name="assessment"
    )
    title = models.CharField(max_length=200)
    instructions = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    # Percentage (0-100). Null means "no pass/fail threshold" — a completed
    # assessment still produces a score, just no passed/not-passed verdict.
    passing_score = models.PositiveIntegerField(null=True, blank=True)
    # Which existing Skill(s) this assessment is meant to demonstrate —
    # reuses opportunities.Skill, the one skill vocabulary shared across
    # the whole platform (see ARCHITECTURE.md). Purely descriptive: nothing
    # here ever writes to a student's StudentSkill rows (see Phase 2.7
    # brief Section 14) — passing an assessment is evidence, not an
    # automatic profile change.
    skills = models.ManyToManyField(Skill, related_name="assessments", blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.title} ({self.opportunity.title})"

    def clean(self):
        super().clean()
        if self.passing_score is not None and not (0 <= self.passing_score <= 100):
            raise ValidationError({"passing_score": "Passing score must be between 0 and 100."})

    @property
    def has_attempts(self):
        """Whether any student has ever started this assessment. Once
        true, question content/scoring is frozen — see
        assessments/services.py::ensure_questions_editable. Title,
        instructions, passing_score, and skills may still be edited
        freely, since score/max_score/passed are computed and stored on
        each AssessmentAttempt at grading time, not recomputed later from
        the assessment's current state — so those edits can never
        retroactively change a result a student already received."""
        return self.attempts.exists()

    def missing_requirements_for_activation(self):
        missing = []
        if not self.title.strip():
            missing.append("Title is required.")
        if not self.questions.exists():
            missing.append("Add at least one question before activating.")
        return missing

    def total_points(self):
        return sum(q.points for q in self.questions.all())


class AssessmentQuestion(models.Model):
    """Deliberately four question types, no more, per the Phase 2.7 brief:
    two auto-graded (multiple_choice/multiple_select) and two that always
    require employer review (short_answer/practical — a text response
    and/or a link to outside work, e.g. a GitHub repo or a deployed site).
    No file upload: the brief explicitly says not to introduce upload
    complexity beyond what the existing protected-resume storage makes
    easy, and a submission link (already-hosted work) covers the same
    need without a second file-storage system."""

    class QuestionType(models.TextChoices):
        MULTIPLE_CHOICE = "multiple_choice", "Multiple choice (one correct answer)"
        MULTIPLE_SELECT = "multiple_select", "Multiple select (one or more correct answers)"
        SHORT_ANSWER = "short_answer", "Short answer (reviewed by employer)"
        PRACTICAL = "practical", "Practical submission (text and/or link, reviewed by employer)"

    AUTO_GRADED_TYPES = {QuestionType.MULTIPLE_CHOICE, QuestionType.MULTIPLE_SELECT}
    MANUAL_REVIEW_TYPES = {QuestionType.SHORT_ANSWER, QuestionType.PRACTICAL}

    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name="questions")
    order = models.PositiveIntegerField(default=0)
    question_type = models.CharField(max_length=20, choices=QuestionType.choices)
    text = models.TextField()
    points = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    required = models.BooleanField(default=True)

    # Only meaningful for multiple_choice/multiple_select. `options` is a
    # list of {"key": "a", "text": "..."} — no correctness information, so
    # it is always safe to hand this field to a student. `correct_keys` is
    # a list of the correct option key(s) and MUST NEVER be serialized on
    # any student-facing endpoint — see assessments/serializers.py, which
    # only ever declares `options` (never `correct_keys`) on the
    # student-facing question serializer.
    options = models.JSONField(default=list, blank=True)
    correct_keys = models.JSONField(default=list, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.text[:60]

    def clean(self):
        super().clean()
        if self.question_type in self.AUTO_GRADED_TYPES:
            option_keys = [o.get("key") for o in self.options]
            if len(self.options) < 2:
                raise ValidationError({"options": "Provide at least two options."})
            if any(not (o.get("text") or "").strip() for o in self.options):
                raise ValidationError({"options": "Every option needs text."})
            if len(set(option_keys)) != len(option_keys):
                raise ValidationError({"options": "Option keys must be unique."})
            if not self.correct_keys or not set(self.correct_keys) <= set(option_keys):
                raise ValidationError(
                    {"correct_keys": "Correct key(s) must reference an existing option."}
                )
            if (
                self.question_type == self.QuestionType.MULTIPLE_CHOICE
                and len(self.correct_keys) != 1
            ):
                raise ValidationError(
                    {"correct_keys": "Multiple choice requires exactly one correct option."}
                )


class AssessmentAttempt(models.Model):
    """One student's attempt at one assessment, tied to the specific
    application it's evidence for — not a free-floating quiz result (see
    ARCHITECTURE.md's "Talent Discovery"-style reasoning applied here:
    the recruitment relationship is the application, so the evidence
    belongs to it). Retries are deliberately not supported in this phase
    — `UniqueConstraint` below makes one attempt per (assessment,
    application) a hard database invariant, not just a UI convention. If
    retries become a real need later, that's an additive change (a new
    "attempt_number" column plus loosening this constraint), not a
    redesign."""

    class Status(models.TextChoices):
        IN_PROGRESS = "in_progress", "In Progress"
        SUBMITTED = "submitted", "Submitted"

    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name="attempts")
    application = models.ForeignKey(
        Application, on_delete=models.CASCADE, related_name="assessment_attempts"
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="assessment_attempts"
    )

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.IN_PROGRESS)
    started_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    # Set once every response has left "pending review" — immediately at
    # submit time if the assessment has no manually-reviewed questions, or
    # after the last manual review otherwise. `graded_at is None` is the
    # single source of truth for "still awaiting review" — see
    # display_status below.
    graded_at = models.DateTimeField(null=True, blank=True)

    # Computed and stored once, at grading time, from data that exists at
    # that moment (the responses' points_awarded and the assessment's
    # question set) — never recomputed later from the assessment's
    # *current* state. This is what makes historical results immune to a
    # later question edit or passing_score change (see Assessment.clean's
    # docstring and ARCHITECTURE.md's "Historical Integrity").
    score = models.PositiveIntegerField(null=True, blank=True)
    max_score = models.PositiveIntegerField(null=True, blank=True)
    passed = models.BooleanField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["assessment", "application"], name="one_attempt_per_assessment_application"
            )
        ]

    def __str__(self):
        return f"{self.student} -> {self.assessment} ({self.status})"

    @property
    def percentage(self):
        if self.score is None or not self.max_score:
            return None
        return round(self.score / self.max_score * 100)

    @property
    def is_awaiting_review(self):
        return self.status == self.Status.SUBMITTED and self.graded_at is None

    @property
    def display_status(self):
        """The small, honest vocabulary from the Phase 2.7 brief: never
        "Verified"/"Certified" — this is evidence, not certification (see
        ARCHITECTURE.md's "Talent Profile Integration" section)."""
        if self.status == self.Status.IN_PROGRESS:
            return "In Progress"
        if self.graded_at is None:
            return "Awaiting Review"
        if self.passed is True:
            return "Passed"
        if self.passed is False:
            return "Not Passed"
        return "Completed"


class AssessmentResponse(models.Model):
    """One question's response within one attempt. For
    multiple_choice/multiple_select, `selected_keys` holds the student's
    chosen option key(s) and grading is immediate and deterministic
    (exact-set match against the question's `correct_keys` — no partial
    credit in this phase, a documented simplification). For
    short_answer/practical, `text_response`/`link_url` hold what the
    student submitted and `points_awarded` stays null until an employer
    reviews it."""

    class ReviewStatus(models.TextChoices):
        AUTO_GRADED = "auto_graded", "Auto-graded"
        PENDING = "pending", "Pending review"
        REVIEWED = "reviewed", "Reviewed"

    attempt = models.ForeignKey(
        AssessmentAttempt, on_delete=models.CASCADE, related_name="responses"
    )
    question = models.ForeignKey(
        AssessmentQuestion, on_delete=models.CASCADE, related_name="responses"
    )

    selected_keys = models.JSONField(default=list, blank=True)
    text_response = models.TextField(blank=True)
    link_url = models.URLField(blank=True)

    # Never trust a client-supplied score — this field is only ever
    # written server-side, by assessments/services.py (immediately for
    # auto-graded questions, or via review_response for manual ones). No
    # serializer anywhere accepts it as writable input from a student.
    points_awarded = models.PositiveIntegerField(null=True, blank=True)
    review_status = models.CharField(
        max_length=20, choices=ReviewStatus.choices, default=ReviewStatus.PENDING
    )
    reviewer_feedback = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["question__order", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["attempt", "question"], name="one_response_per_attempt_question"
            )
        ]

    def __str__(self):
        return f"Response to Q{self.question_id} on attempt {self.attempt_id}"
