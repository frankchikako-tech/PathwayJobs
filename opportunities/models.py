from datetime import date

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from employers.models import Employer


class Skill(models.Model):
    """Deliberately minimal: a flat, deduplicated lookup table, not a
    taxonomy system. Names are looked up case-insensitively (see
    get_or_create_skill below) so "Python" and "python" don't become two
    rows. One vocabulary shared by opportunity requirements (Phase 2.3)
    and student-reported skills/projects/experience (Phase 2.5) — not
    duplicated per app."""

    name = models.CharField(max_length=100, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


def get_or_create_skill(name):
    name = name.strip()
    existing = Skill.objects.filter(name__iexact=name).first()
    if existing:
        return existing
    return Skill.objects.create(name=name)


def parse_skill_names(raw_text):
    """Comma-separated free text -> a deduplicated (case-insensitive) list
    of skill names, preserving the first-seen casing. Used everywhere a
    form collects skills as a single text input rather than a picker."""
    if not raw_text:
        return []
    seen = set()
    names = []
    for chunk in raw_text.split(","):
        name = chunk.strip()
        key = name.lower()
        if name and key not in seen:
            seen.add(key)
            names.append(name)
    return names


class Opportunity(models.Model):
    class OpportunityType(models.TextChoices):
        JOB = "job", "Job"
        INTERNSHIP = "internship", "Internship"
        EXPERIENCE = "experience", "Real-World Experience"

    class EmploymentType(models.TextChoices):
        FULL_TIME = "full_time", "Full-time"
        PART_TIME = "part_time", "Part-time"
        CONTRACT = "contract", "Contract"
        TEMPORARY = "temporary", "Temporary"
        INTERNSHIP = "internship", "Internship"
        INTERNSHIP_TO_FULL_TIME = "internship_to_full_time", "Internship + potential full-time"
        INTERNSHIP_TO_PART_TIME = "internship_to_part_time", "Internship + potential part-time"

    # Which EmploymentType values are valid for each OpportunityType — the
    # only place this mapping lives, so the model, form, and any future
    # caller all validate against the same rule.
    EMPLOYMENT_TYPES_FOR_OPPORTUNITY_TYPE = {
        OpportunityType.JOB: {
            EmploymentType.FULL_TIME,
            EmploymentType.PART_TIME,
            EmploymentType.CONTRACT,
            EmploymentType.TEMPORARY,
        },
        OpportunityType.INTERNSHIP: {
            EmploymentType.INTERNSHIP,
            EmploymentType.INTERNSHIP_TO_FULL_TIME,
            EmploymentType.INTERNSHIP_TO_PART_TIME,
        },
        # An experience opportunity isn't an employment relationship at all —
        # no EmploymentType value is valid for it. `clean()` below rejects any
        # non-blank employment_type the same way it would reject a mismatched
        # one for job/internship, so this needs no special-case code, just
        # this empty set.
        OpportunityType.EXPERIENCE: set(),
    }

    class EducationRequirement(models.TextChoices):
        NONE = "none", "No degree required"
        CERTIFICATE = "certificate", "Certificate"
        ASSOCIATE = "associate", "Associate degree"
        BACHELOR = "bachelor", "Bachelor's degree"
        MASTER = "master", "Master's degree"

    class ExperienceRequirement(models.TextChoices):
        NONE = "none", "No experience required"
        ENTRY = "entry", "Entry level"
        ONE_TO_TWO = "1_2", "1-2 years"
        TWO_TO_FIVE = "2_5", "2-5 years"
        FIVE_PLUS = "5_plus", "5+ years"

    class CompensationType(models.TextChoices):
        RANGE = "range", "Pay range"
        UNPAID = "unpaid", "Unpaid"
        COMPETITIVE = "competitive", "Competitive (undisclosed)"

    class PayPeriod(models.TextChoices):
        HOUR = "hour", "Per hour"
        DAY = "day", "Per day"
        WEEK = "week", "Per week"
        MONTH = "month", "Per month"
        YEAR = "year", "Per year"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        PAUSED = "paused", "Paused"
        CLOSED = "closed", "Closed"
        ARCHIVED = "archived", "Archived"

    employer = models.ForeignKey(Employer, on_delete=models.CASCADE, related_name="opportunities")

    title = models.CharField(max_length=200)
    opportunity_type = models.CharField(max_length=20, choices=OpportunityType.choices)
    employment_type = models.CharField(max_length=30, choices=EmploymentType.choices, blank=True)
    description = models.TextField(blank=True)

    location = models.CharField(max_length=255, blank=True)
    work_mode = models.CharField(max_length=20, choices=Employer.WorkMode.choices, blank=True)

    required_skills = models.ManyToManyField(Skill, related_name="required_for", blank=True)
    preferred_skills = models.ManyToManyField(Skill, related_name="preferred_for", blank=True)

    education_requirement = models.CharField(
        max_length=20, choices=EducationRequirement.choices, blank=True
    )
    education_notes = models.CharField(max_length=255, blank=True)
    experience_requirement = models.CharField(
        max_length=20, choices=ExperienceRequirement.choices, blank=True
    )

    compensation_type = models.CharField(
        max_length=20, choices=CompensationType.choices, blank=True
    )
    compensation_min = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    compensation_max = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    compensation_currency = models.CharField(
        max_length=3, blank=True, help_text="ISO 4217 code, e.g. USD, NGN, EUR"
    )
    pay_period = models.CharField(max_length=10, choices=PayPeriod.choices, blank=True)

    application_deadline = models.DateField(null=True, blank=True)
    # For job/internship this is informational only — not an application-slot
    # limit (see missing_fields_for_publish/ARCHITECTURE.md, unchanged since
    # Phase 2.3). For an EXPERIENCE opportunity it becomes a real, enforced
    # capacity — see experiences/services.py::accept_applicant_into_experience,
    # the only place this field's meaning differs by opportunity_type.
    openings = models.PositiveIntegerField(default=1)

    # Fields meaningful primarily for EXPERIENCE opportunities (Phase 2.8) —
    # left blank/null and simply unused for job/internship, same pattern as
    # education_requirement/experience_requirement already being optional,
    # not-always-applicable fields on this one model. Deliberately kept here
    # rather than on a separate model: an experience opportunity IS an
    # Opportunity (Option A from the Phase 2.8 brief), not a parallel
    # product — see ARCHITECTURE.md's "Experience Opportunities".
    expected_outcomes = models.TextField(
        blank=True, help_text="What should the student be able to do or show afterward?"
    )
    duration_weeks = models.PositiveIntegerField(null=True, blank=True)
    weekly_hours_estimate = models.PositiveIntegerField(null=True, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    published_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    # Orthogonal staff-moderation gate (Phase 3.4), deliberately separate
    # from `status` above: `status` is the employer's own lifecycle
    # (draft/published/paused/closed/archived) and staff moderation must
    # never repurpose one of those values, or a restored opportunity could
    # come back in the wrong lifecycle state. Same pattern as
    # StudentProfile.visibility vs is_discoverable (Phase 2.6). The
    # moderation reason itself lives only in AuditLog.metadata, never
    # duplicated here.
    is_disabled_by_staff = models.BooleanField(default=False)
    disabled_at = models.DateTimeField(null=True, blank=True)
    disabled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status"]),
            models.Index(fields=["opportunity_type"]),
            models.Index(fields=["work_mode"]),
            models.Index(fields=["published_at"]),
            models.Index(fields=["application_deadline"]),
            models.Index(fields=["is_disabled_by_staff"]),
        ]
        verbose_name_plural = "opportunities"

    def __str__(self):
        return f"{self.title} ({self.get_status_display()})"

    def clean(self):
        super().clean()
        if self.employment_type:
            valid_types = self.EMPLOYMENT_TYPES_FOR_OPPORTUNITY_TYPE.get(
                self.opportunity_type, set()
            )
            if self.employment_type not in valid_types:
                raise ValidationError(
                    {
                        "employment_type": (
                            f"'{self.employment_type}' is not a valid employment type for "
                            f"opportunity type '{self.opportunity_type}'."
                        )
                    }
                )
        if self.compensation_min is not None and self.compensation_max is not None:
            if self.compensation_max < self.compensation_min:
                raise ValidationError(
                    {"compensation_max": "Maximum compensation cannot be below the minimum."}
                )
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "End date cannot be before the start date."})

    @property
    def is_expired(self):
        return bool(self.application_deadline and self.application_deadline < date.today())

    def missing_fields_for_publish(self):
        """Returns a list of human-readable reasons this opportunity is not
        publishable yet. Empty list means it can be published. Kept as
        plain, readable checks rather than a generic rules engine — there
        are only a handful of rules and they're not expected to grow much."""
        missing = []
        if not self.title.strip():
            missing.append("Title is required.")
        if not self.description.strip():
            missing.append("Description is required.")
        if not self.work_mode:
            missing.append("Work arrangement (remote/hybrid/on-site) is required.")
        if (
            self.work_mode
            and self.work_mode != Employer.WorkMode.REMOTE
            and not self.location.strip()
        ):
            missing.append("Location is required unless the opportunity is fully remote.")
        if self.opportunity_type != self.OpportunityType.EXPERIENCE and not self.employment_type:
            missing.append("Employment type is required.")
        if self.application_deadline and self.application_deadline < date.today():
            missing.append("Application deadline is in the past.")
        if self.openings < 1:
            missing.append("Number of openings must be at least 1.")
        return missing

    def can_publish(self):
        return not self.missing_fields_for_publish()
