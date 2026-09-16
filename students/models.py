from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from applications.models import validate_resume_file
from applications.storage import protected_storage
from employers.models import Employer
from opportunities.models import Skill


def _validate_date_range(start_date, end_date, is_current, current_label="currently active"):
    """Shared by Education/Project/Experience — the same three rules apply
    to all three: an end date can't precede the start date, and a record
    marked "currently active" can't also carry an end date."""
    if is_current and end_date:
        raise ValidationError({"end_date": f"Remove the end date, or uncheck '{current_label}'."})
    if start_date and end_date and end_date < start_date:
        raise ValidationError({"end_date": "End date cannot be before the start date."})


class StudentProfile(models.Model):
    class Visibility(models.TextChoices):
        PUBLIC = "public", "Public"
        PRIVATE = "private", "Private"
        # A third option (e.g. "employers_only") can be added here later
        # without a schema change — this is a plain CharField with choices,
        # not a boolean, specifically so that's possible.

    class WorkModePreference(models.TextChoices):
        REMOTE = "remote", "Remote"
        HYBRID = "hybrid", "Hybrid"
        ONSITE = "onsite", "On-site"
        FLEXIBLE = "flexible", "Flexible"

    class Availability(models.TextChoices):
        IMMEDIATE = "immediate", "Immediately"
        WITHIN_1_MONTH = "within_1_month", "Within 1 month"
        WITHIN_3_MONTHS = "within_3_months", "Within 3 months"
        NOT_AVAILABLE = "not_available", "Not currently available"

    class EmploymentInterest(models.TextChoices):
        INTERNSHIP = "internship", "Internship"
        PART_TIME = "part_time", "Part-time"
        FULL_TIME = "full_time", "Full-time"
        CONTRACT = "contract", "Contract"
        APPRENTICESHIP = "apprenticeship", "Apprenticeship"
        VOLUNTEER = "volunteer", "Volunteer"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="student_profile"
    )

    headline = models.CharField(max_length=150, blank=True)
    about = models.TextField(blank=True)
    avatar = models.ImageField(upload_to="student_avatars/", blank=True, null=True)

    country = models.CharField(max_length=100, blank=True)
    city = models.CharField(max_length=100, blank=True)
    linkedin_url = models.URLField(blank=True)
    github_url = models.URLField(blank=True)
    portfolio_url = models.URLField(blank=True)

    # Reuses the exact same protected storage and file validator as
    # Application.resume (applications/models.py) — not a second
    # file-security system. A profile resume is copied into its own file
    # at application time (see applications/services.py), so a later
    # change here never mutates a resume already attached to a submitted
    # application.
    resume = models.FileField(
        upload_to="student_resumes/%Y/%m/",
        storage=protected_storage,
        blank=True,
        null=True,
        validators=[validate_resume_file],
    )

    visibility = models.CharField(
        max_length=20, choices=Visibility.choices, default=Visibility.PRIVATE
    )
    # Deliberately separate from `visibility`, not a duplicate of it — see
    # ARCHITECTURE.md "Talent Discovery" for the reasoning. A public profile
    # URL a student chooses to share is a different consent level than
    # appearing unprompted in an employer's search results; discovery
    # requires BOTH visibility=PUBLIC and is_discoverable=True (see
    # students/queries.py::discoverable_profiles_queryset). Defaults to
    # False, matching this field's opt-in, privacy-first default.
    is_discoverable = models.BooleanField(
        default=False,
        help_text="Allow employers to find your profile in talent search. Only takes effect "
        "when your profile visibility is also set to Public.",
    )

    work_mode_preference = models.CharField(
        max_length=20, choices=WorkModePreference.choices, blank=True
    )
    employment_interest = models.JSONField(default=list, blank=True)
    availability = models.CharField(max_length=20, choices=Availability.choices, blank=True)
    preferred_locations = models.CharField(max_length=255, blank=True)

    # Phase 3.6 — separate from `is_discoverable` (which controls whether
    # a profile appears in talent-search results at all): this controls
    # whether an employer who *can already see* the profile is allowed to
    # initiate an engagement action (CandidateInterest/OpportunityInvitation)
    # against it. Defaults True (an active, opt-out setting, same posture
    # as NotificationPreference's defaults) — students building a public,
    # discoverable profile are assumed to want employers to be able to
    # reach out unless they say otherwise; disabling it never affects an
    # application the student themselves already submitted.
    allow_employer_contact = models.BooleanField(
        default=True,
        help_text="Allow employers to contact me — express interest in my profile or invite "
        "me to apply to an opportunity.",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user.username}'s profile"

    def clean(self):
        super().clean()
        if self.employment_interest:
            valid = set(self.EmploymentInterest.values)
            invalid = [v for v in self.employment_interest if v not in valid]
            if invalid:
                raise ValidationError({"employment_interest": f"Invalid choice(s): {invalid}."})

    # Equally-weighted, deterministic — no field here is ever guessed or
    # hard-coded; each check is a real fact about this profile's data.
    #
    # Uses `bool(self.education.all())` rather than `.education.exists()`
    # deliberately: .exists() always issues a fresh query even when the
    # relation was prefetch_related'd, while .all() reuses the prefetch
    # cache. This is the *same* calculation either way (identical results),
    # just efficient when Phase 2.6's talent discovery prefetches these
    # relations across many profiles at once instead of one at a time.
    def profile_completeness(self):
        checks = [
            bool(self.headline.strip()),
            bool(self.about.strip()),
            bool(self.country.strip() or self.city.strip()),
            bool(self.education.all()),
            bool(self.skills.all()),
            bool(self.projects.all()),
            bool(self.experiences.all()),
            bool(self.work_mode_preference or self.employment_interest or self.availability),
        ]
        return round(sum(checks) / len(checks) * 100)


class Education(models.Model):
    student_profile = models.ForeignKey(
        StudentProfile, on_delete=models.CASCADE, related_name="education"
    )
    institution = models.CharField(max_length=255)
    program = models.CharField(
        max_length=255, blank=True, help_text="Degree, certificate, or program name"
    )
    field_of_study = models.CharField(max_length=255, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    currently_studying = models.BooleanField(default=False)
    description = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-currently_studying", "-end_date", "-start_date"]

    def __str__(self):
        return f"{self.program or 'Education'} at {self.institution}"

    def clean(self):
        super().clean()
        _validate_date_range(
            self.start_date, self.end_date, self.currently_studying, "currently studying"
        )


class StudentSkill(models.Model):
    class Proficiency(models.TextChoices):
        BEGINNER = "beginner", "Beginner"
        INTERMEDIATE = "intermediate", "Intermediate"
        ADVANCED = "advanced", "Advanced"
        EXPERT = "expert", "Expert"

    student_profile = models.ForeignKey(
        StudentProfile, on_delete=models.CASCADE, related_name="skills"
    )
    skill = models.ForeignKey(Skill, on_delete=models.CASCADE, related_name="student_skills")
    proficiency = models.CharField(
        max_length=20, choices=Proficiency.choices, default=Proficiency.INTERMEDIATE
    )
    # Reserved for a future verification workflow (e.g. an employer or
    # assessment confirming this skill). Nothing in Phase 2.5 ever sets
    # this to True — a self-reported skill must never display as
    # verified without an actual verification mechanism behind it.
    is_verified = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["skill__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["student_profile", "skill"], name="unique_student_skill"
            )
        ]

    def __str__(self):
        return f"{self.skill.name} ({self.get_proficiency_display()})"


class Project(models.Model):
    student_profile = models.ForeignKey(
        StudentProfile, on_delete=models.CASCADE, related_name="projects"
    )
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    role = models.CharField(max_length=150, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    is_current = models.BooleanField(default=False)
    project_url = models.URLField(blank=True)
    github_url = models.URLField(blank=True)
    image = models.ImageField(upload_to="student_projects/", blank=True, null=True)
    skills_used = models.ManyToManyField(Skill, related_name="projects", blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_current", "-end_date", "-start_date", "-created_at"]

    def __str__(self):
        return self.title

    def clean(self):
        super().clean()
        _validate_date_range(self.start_date, self.end_date, self.is_current, "currently active")


class Experience(models.Model):
    class EmploymentType(models.TextChoices):
        FULL_TIME = "full_time", "Full-time"
        PART_TIME = "part_time", "Part-time"
        INTERNSHIP = "internship", "Internship"
        CONTRACT = "contract", "Contract"
        VOLUNTEER = "volunteer", "Volunteer"
        FREELANCE = "freelance", "Freelance"
        APPRENTICESHIP = "apprenticeship", "Apprenticeship"

    student_profile = models.ForeignKey(
        StudentProfile, on_delete=models.CASCADE, related_name="experiences"
    )
    job_title = models.CharField(max_length=200)
    organization = models.CharField(max_length=200)
    employment_type = models.CharField(max_length=20, choices=EmploymentType.choices, blank=True)
    location = models.CharField(max_length=255, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    is_current = models.BooleanField(default=False)
    description = models.TextField(blank=True)
    skills_used = models.ManyToManyField(Skill, related_name="experiences", blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_current", "-end_date", "-start_date", "-created_at"]

    def __str__(self):
        return f"{self.job_title} at {self.organization}"

    def clean(self):
        super().clean()
        _validate_date_range(
            self.start_date, self.end_date, self.is_current, "currently working here"
        )


class Certification(models.Model):
    student_profile = models.ForeignKey(
        StudentProfile, on_delete=models.CASCADE, related_name="certifications"
    )
    name = models.CharField(max_length=200)
    issuing_organization = models.CharField(max_length=200, blank=True)
    issue_date = models.DateField(null=True, blank=True)
    expiration_date = models.DateField(null=True, blank=True)
    credential_id = models.CharField(max_length=100, blank=True)
    credential_url = models.URLField(blank=True)
    # Same reservation as StudentSkill.is_verified — never set in Phase 2.5.
    is_verified = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-issue_date", "-created_at"]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.issue_date and self.expiration_date and self.expiration_date < self.issue_date:
            raise ValidationError(
                {"expiration_date": "Expiration date cannot be before the issue date."}
            )


class SavedCandidate(models.Model):
    """A lightweight bookmark, not a recruiting CRM: which employers saved
    which students during talent discovery. No pipeline, no stages, no
    notes — ApplicationNote (applications app) already covers per-opportunity
    commentary once a real application exists; this is just "come back to
    this profile later," independent of any application."""

    employer = models.ForeignKey(
        Employer, on_delete=models.CASCADE, related_name="saved_candidates"
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_by_employers"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["employer", "student"], name="unique_saved_candidate")
        ]

    def __str__(self):
        return f"{self.employer} saved {self.student}"
