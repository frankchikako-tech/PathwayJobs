from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from applications.models import Application
from opportunities.models import Opportunity, Skill


class ExperienceTask(models.Model):
    """A piece of real work every accepted participant in an experience
    opportunity is asked to do — belongs to the `Opportunity` itself (one
    shared task list for everyone accepted), not to an individual
    participation. Same structural choice as `assessments.AssessmentQuestion`
    belonging to the `Assessment`, not to an individual attempt — see
    ARCHITECTURE.md's "Experience Opportunities" for why that parallel was
    deliberate: it's the simplest model that still supports the product,
    and per-student personalized task lists were never asked for."""

    opportunity = models.ForeignKey(
        Opportunity, on_delete=models.CASCADE, related_name="experience_tasks"
    )
    order = models.PositiveIntegerField(default=0)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    instructions = models.TextField(blank=True)
    due_date = models.DateField(null=True, blank=True)
    required = models.BooleanField(default=True)
    # Reuses the one platform skill vocabulary (opportunities.Skill) — not a
    # second taxonomy, same pattern as Assessment.skills.
    skills = models.ManyToManyField(Skill, related_name="experience_tasks", blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.title


class ExperienceParticipation(models.Model):
    """Created the moment an employer accepts a student's application into
    a real-world experience opportunity — a separate concept from the
    `Application` itself (a student can apply without ever participating;
    see the Phase 2.8 brief's "Application != Participation"). One
    participation per application, enforced by `application` being a
    `OneToOneField` — no retries/re-acceptance of the same application.

    Deliberately NOT linked to, or ever used to auto-populate,
    `students.Experience` (the Phase 2.5 self-reported work-history
    section of a student's profile) — see ARCHITECTURE.md's "Experience
    Opportunities" for why conflating a self-reported claim with a
    platform-recorded one would misrepresent both."""

    class Status(models.TextChoices):
        ACCEPTED = "accepted", "Accepted"
        IN_PROGRESS = "in_progress", "In Progress"
        COMPLETED = "completed", "Completed"
        WITHDRAWN = "withdrawn", "Withdrawn"
        CANCELLED = "cancelled", "Cancelled"

    application = models.OneToOneField(
        Application, on_delete=models.CASCADE, related_name="experience_participation"
    )
    # Stored directly alongside `application`, not only derived through it —
    # same intentional redundancy as Application storing both `opportunity`
    # and `student` directly rather than requiring a join every time
    # ownership needs checking.
    opportunity = models.ForeignKey(
        Opportunity, on_delete=models.CASCADE, related_name="experience_participants"
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="experience_participations"
    )

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACCEPTED)
    accepted_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-accepted_at"]

    def __str__(self):
        return f"{self.student} in {self.opportunity} ({self.status})"

    def demonstrated_skills(self):
        """Distinct `opportunities.Skill` rows tagged across this
        experience's tasks — the "Skills: Python, Django, Git" line in the
        Phase 2.8 brief's evidence example. Reuses the one platform skill
        vocabulary, never a second taxonomy.

        Deliberately built from `self.opportunity.experience_tasks.all()` /
        `task.skills.all()` in Python rather than a fresh `Skill.objects
        .filter(...)` query — the former reuses `prefetch_related(
        "opportunity__experience_tasks__skills")` when the caller has done
        it (e.g. the student dashboard's evidence list), the latter would
        issue one query per participation regardless of any prefetch,
        defeating it. Same prefetch-cache-friendly reasoning as
        StudentProfile.profile_completeness()."""
        seen = {}
        for task in self.opportunity.experience_tasks.all():
            for skill in task.skills.all():
                seen[skill.pk] = skill
        return list(seen.values())

    def progress(self):
        """(submitted_required_count, total_required_count, percent). Always
        computed fresh from real `TaskSubmission` rows — never a stored,
        independently-editable number, so it can't drift from reality or be
        client-manipulated. Returns percent=None when there are no required
        tasks yet, rather than fabricating 100% or 0%."""
        required_tasks = list(self.opportunity.experience_tasks.filter(required=True))
        total = len(required_tasks)
        if total == 0:
            return 0, 0, None
        submitted = TaskSubmission.objects.filter(
            participation=self, task__in=required_tasks, is_submitted=True
        ).count()
        return submitted, total, round(submitted / total * 100)


class TaskSubmission(models.Model):
    """A student's work for one task within one participation. Not
    pre-created for every task up front — its mere existence (with
    `is_submitted=False`) represents a saved-but-unsubmitted draft; no row
    at all means "not started." `points_awarded`/rating fields deliberately
    do not exist here — Phase 2.8 records what was submitted, not how good
    it was (see ARCHITECTURE.md; that's Phase 2.9's job)."""

    participation = models.ForeignKey(
        ExperienceParticipation, on_delete=models.CASCADE, related_name="task_submissions"
    )
    task = models.ForeignKey(ExperienceTask, on_delete=models.CASCADE, related_name="submissions")

    text_response = models.TextField(blank=True)
    link_url = models.URLField(blank=True)

    is_submitted = models.BooleanField(default=False)
    submitted_at = models.DateTimeField(null=True, blank=True)

    reviewed = models.BooleanField(default=False)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["task__order", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["participation", "task"], name="one_submission_per_participation_task"
            )
        ]

    def __str__(self):
        return f"Submission for task {self.task_id} by {self.participation.student_id}"

    def clean(self):
        super().clean()
        if self.is_submitted and not self.text_response.strip() and not self.link_url.strip():
            raise ValidationError("Provide a written response and/or a link before submitting.")


_RATING_VALIDATORS = [MinValueValidator(1), MaxValueValidator(5)]
_RATING_FIELD_KWARGS = {
    "null": True,
    "blank": True,
    "validators": _RATING_VALIDATORS,
    "help_text": "1 (Needs Significant Improvement) to 5 (Exceptional).",
}


class ExperienceEvaluation(models.Model):
    """The employer's structured performance evaluation of a *completed*
    real-world experience — evidence-based performance evaluation, not a
    generic rating system (see ARCHITECTURE.md's "Employer Evaluation").
    Deliberately holds only `participation` as its foreign key: `student`
    (`participation.student`), `employer` (`participation.opportunity
    .employer`), and `opportunity` (`participation.opportunity`) are all
    stable once a participation exists — nothing in this codebase ever
    reassigns an opportunity's employer or a participation's student — so
    duplicating those as extra columns would be redundant denormalization,
    not a historical-integrity safeguard. Compare `AssessmentAttempt`,
    which *does* store `student` directly alongside `application`, because
    that field genuinely saves a join on every ownership check across a
    much hotter code path (talent discovery, dashboards); an evaluation is
    fetched by participation ID directly, so no such case exists here.

    `OneToOneField(participation)` is what actually enforces "at most one
    evaluation per participation" — the same DB-level pattern as
    `Employer`/`StudentProfile`, not an extra explicit UniqueConstraint.

    Two statuses, not three: nothing ever transitions *out of* SUBMITTED,
    so "submitted" already means locked/immutable — a separate LOCKED
    status would be redundant. Same simplification Phase 2.7 made for
    `AssessmentAttempt` (IN_PROGRESS/SUBMITTED only, no separate "graded"
    status)."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SUBMITTED = "submitted", "Submitted"

    class Recommendation(models.TextChoices):
        YES = "yes", "Yes"
        MAYBE = "maybe", "Maybe"
        NO = "no", "No"

    participation = models.OneToOneField(
        ExperienceParticipation, on_delete=models.CASCADE, related_name="evaluation"
    )

    # Structured performance dimensions — deliberately labeled "ratings," not
    # "stars," per the Phase 2.9 brief. Nullable because a DRAFT may be
    # incomplete; all eight are required before SUBMITTED (see
    # missing_fields_for_submission below).
    quality_of_work = models.PositiveSmallIntegerField(**_RATING_FIELD_KWARGS)
    reliability = models.PositiveSmallIntegerField(**_RATING_FIELD_KWARGS)
    communication = models.PositiveSmallIntegerField(**_RATING_FIELD_KWARGS)
    problem_solving = models.PositiveSmallIntegerField(**_RATING_FIELD_KWARGS)
    ability_to_learn = models.PositiveSmallIntegerField(**_RATING_FIELD_KWARGS)
    deadline_management = models.PositiveSmallIntegerField(**_RATING_FIELD_KWARGS)
    professionalism = models.PositiveSmallIntegerField(**_RATING_FIELD_KWARGS)
    overall_performance = models.PositiveSmallIntegerField(**_RATING_FIELD_KWARGS)

    # Qualitative feedback — encouraged, not required for submission (the
    # Phase 2.9 brief's own "Required" list under "Draft Validation" lists
    # only the ratings and the two recommendation fields below, not these).
    strengths = models.TextField(blank=True, max_length=2000)
    areas_for_improvement = models.TextField(blank=True, max_length=2000)
    overall_comments = models.TextField(blank=True, max_length=3000)

    # Forward-looking employer signals — feedback, never a guarantee or an
    # automatic hiring/ranking mechanism (see ARCHITECTURE.md's "no generic
    # ratings" boundary).
    would_work_again = models.CharField(max_length=10, choices=Recommendation.choices, blank=True)
    would_consider_hiring = models.CharField(
        max_length=10, choices=Recommendation.choices, blank=True
    )

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    submitted_at = models.DateTimeField(null=True, blank=True)

    REQUIRED_RATING_FIELDS = (
        ("quality_of_work", "Quality of work"),
        ("reliability", "Reliability"),
        ("communication", "Communication"),
        ("problem_solving", "Problem solving"),
        ("ability_to_learn", "Ability to learn"),
        ("deadline_management", "Meeting deadlines"),
        ("professionalism", "Professionalism"),
        ("overall_performance", "Overall performance"),
    )

    def __str__(self):
        return f"Evaluation of {self.participation.student} ({self.status})"

    @property
    def student(self):
        return self.participation.student

    @property
    def employer(self):
        return self.participation.opportunity.employer

    @property
    def opportunity(self):
        return self.participation.opportunity

    def missing_fields_for_submission(self):
        """Mirrors Opportunity.missing_fields_for_publish() /
        Assessment.missing_requirements_for_activation() — plain, readable
        checks rather than a generic rules engine."""
        missing = []
        for field_name, label in self.REQUIRED_RATING_FIELDS:
            if getattr(self, field_name) is None:
                missing.append(f"{label} rating is required.")
        if not self.would_work_again:
            missing.append('"Would you work with this student again?" is required.')
        if not self.would_consider_hiring:
            missing.append('"Would you consider hiring this student?" is required.')
        return missing


class ExperienceEvaluationSkill(models.Model):
    """One employer-provided rating for one skill relevant to the
    experience. Reuses the one platform `opportunities.Skill` vocabulary —
    never a second taxonomy. Only skills already tagged on at least one of
    the opportunity's tasks may be evaluated (enforced in
    experiences/services.py, mirroring how ExperienceParticipation
    .demonstrated_skills() already defines "relevant skills" for the
    student-facing evidence display) — an employer cannot rate an
    unrelated skill just because it exists somewhere on the platform."""

    evaluation = models.ForeignKey(
        ExperienceEvaluation, on_delete=models.CASCADE, related_name="skill_evaluations"
    )
    skill = models.ForeignKey(Skill, on_delete=models.CASCADE, related_name="+")
    rating = models.PositiveSmallIntegerField(validators=_RATING_VALIDATORS)
    comment = models.TextField(blank=True, max_length=1000)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["skill__name"]
        constraints = [
            models.UniqueConstraint(fields=["evaluation", "skill"], name="unique_evaluation_skill")
        ]

    def __str__(self):
        return f"{self.skill.name}: {self.rating}"
