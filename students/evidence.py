"""Evidence Profile aggregation (Phase 3.0) — a read-oriented layer over
data that already exists across `students`, `assessments`, and
`experiences`. Nothing here is a new source of truth: every value is
computed fresh from the same models/managers every other phase already
built and tested, never copied into a new table. See ARCHITECTURE.md's
"Evidence Profile" section for the full design rationale.

Evidence classification (the Phase 3.0 brief's "A/B/C/D" distinction):

  A. Self-declared   — StudentProfile/Education/Project/Experience/
                        Certification/StudentSkill. Entered by the
                        student, never independently checked.
  B. Platform-recorded — a graded AssessmentAttempt, a completed
                        ExperienceParticipation, a submitted
                        TaskSubmission. The platform observed these
                        happen; it did not evaluate their quality.
  C. Employer-provided — a submitted ExperienceEvaluation. An employer's
                        own judgment, never edited by the student.
  D. Verified         — see below.

Phase 3.0 hard-coded `verified=False` on every card, structurally, because
nothing could ever set it otherwise yet. Phase 3.1 (`verification` app)
adds a real, auditable `EvidenceVerification` model and makes `verified`
real: it is `True` only when an *active*, *independently verified*
`EvidenceVerification` record exists for that exact item — never for
"platform recorded" or "employer confirmed" levels, which remain
`verified=False` (that field has always specifically meant "independently
verified," matching `NOT_VERIFIED_LABEL` below) — and adds a richer
`verification` sub-object (`level`/`level_label`/`explanation`/
`verified_at`) alongside it for the new three-level distinction. See
verification/models.py and ARCHITECTURE.md's "Evidence Verification"
section.
"""

from django.db.models import Count

from applications.models import Application
from assessments.models import AssessmentAttempt
from experiences.models import ExperienceEvaluation, ExperienceParticipation, TaskSubmission
from verification.models import EvidenceVerification
from verification.queries import active_verifications_by_source_id, verification_badge

from .models import StudentProfile

VerificationLevel = EvidenceVerification.Level
VerificationSourceType = EvidenceVerification.SourceType


class EvidenceSource:
    """Plain string constants, not a model field or a `TextChoices` on any
    model — there is nothing in the database to migrate here. This is
    metadata *about* existing rows, computed at read time, matching the
    "Option A" foundation choice documented in ARCHITECTURE.md."""

    SELF_DECLARED = "self_declared"
    PLATFORM_RECORDED = "platform_recorded"
    EMPLOYER_PROVIDED = "employer_provided"
    # Reserved, not produced by anything in this module yet — no evidence
    # item anywhere sets `source=VERIFIED` or `verified=True` in Phase
    # 3.0. Phase 3.1 (verification/models.py) implements real
    # verification as a *separate axis* from `source` — a card's `source`
    # still only ever describes where the data originated (self-declared/
    # platform-recorded/employer-provided), never "verified"; trust level
    # is the new `verification` sub-object each card carries instead. This
    # constant stays unused/reserved for the same reason it always was:
    # nothing anywhere sets `source=VERIFIED`. See ARCHITECTURE.md's
    # "Evidence Verification" section.
    VERIFIED = "verified"

    LABELS = {
        SELF_DECLARED: "Self-declared",
        PLATFORM_RECORDED: "Recorded by PathwayJobs",
        EMPLOYER_PROVIDED: "Evaluated by employer",
        VERIFIED: "Verified",
    }


NOT_VERIFIED_LABEL = "Not independently verified"
INDEPENDENTLY_VERIFIED_LABEL = "Independently verified"


def _verification_fields(default_level, active_verification):
    """The three verification-related keys every platform-recorded/
    employer-provided card carries: `verified` (bool), `verification_label`
    (the existing Phase 3.0 field — unchanged in meaning: "independently
    verified," not "has some verification record"), and `verification`
    (the new, richer Phase 3.1 badge — see verification/queries.py's
    `verification_badge`). `default_level` is the level this evidence
    already implies just by existing (PLATFORM_RECORDED for a graded
    attempt/completed participation/submitted task, EMPLOYER_CONFIRMED for
    a submitted evaluation, since an evaluation *is* the employer's
    confirmed judgment by construction) — `active_verification`, when
    present, always wins, since staff/employer action can only ever raise
    the level shown, never lower what's already implied."""
    level = active_verification.level if active_verification else default_level
    verified_at = active_verification.verified_at if active_verification else None
    is_independently_verified = level == VerificationLevel.INDEPENDENTLY_VERIFIED
    return {
        "verified": is_independently_verified,
        "verification_label": (
            INDEPENDENTLY_VERIFIED_LABEL if is_independently_verified else NOT_VERIFIED_LABEL
        ),
        "verification": verification_badge(level, verified_at),
    }


def _employer_for(viewer_user):
    if viewer_user is None or not viewer_user.is_authenticated:
        return None
    return getattr(viewer_user, "employer_profile", None)


def can_view_evidence_profile(profile_owner, profile, viewer_user):
    """Whether `viewer_user` may see this student's evidence profile at
    all (the page-level gate). A deliberate *union* of the three access
    paths that already exist elsewhere in this codebase — never a new,
    fourth rule, and never a merge of their internal logic (each still
    uses exactly its own established condition):

      1. The owner previewing their own page (any visibility) — same as
         PublicStudentProfileView.
      2. `visibility == PUBLIC` — same as PublicStudentProfileView; this
         alone already covers the talent-discovery path too, since
         discovery itself requires visibility=PUBLIC as a precondition
         (Phase 2.6), so nothing extra is needed for that path here.
      3. An employer who has a recruitment relationship with this student
         via an `Application` to one of their own opportunities — the
         *same* rule `EmployerApplicationDetailView`'s `candidate_profile`
         already applies (Phase 2.4/2.5), extended here rather than
         re-invented, because an employer who can already see this
         student's full profile on the candidate-review page should not
         be blocked from the same information one click away.

    Once this passes, the self-declared section is visible. Whether the
    platform-recorded/employer-provided sections show anything is a
    *separate*, per-section, per-viewer question — see
    `build_evidence_profile`'s `employer_scope` handling below; passing
    this gate does not by itself reveal any assessment/experience/
    evaluation data belonging to a *different* employer."""
    if (
        viewer_user is not None
        and viewer_user.is_authenticated
        and viewer_user.id == profile_owner.id
    ):
        return True
    if profile.visibility == StudentProfile.Visibility.PUBLIC:
        return True
    employer = _employer_for(viewer_user)
    if employer is not None:
        return Application.objects.filter(
            student=profile_owner, opportunity__employer=employer
        ).exists()
    return False


def _certifications_with_verification(profile):
    """Certifications start at "claimed" (Level 1) — no ladder entry, no
    badge at all — unless staff has independently verified one, in which
    case `.verification` (attached directly to the model instance, same
    pre-joined-in-Python pattern used throughout this codebase rather than
    a template-side dict lookup) carries the real badge. Never
    employer-confirmable — see verification/services.py's
    `EMPLOYER_CONFIRMABLE_SOURCE_TYPES` docstring for why."""
    certifications = list(profile.certifications.all())
    active = active_verifications_by_source_id(
        VerificationSourceType.CERTIFICATION, [c.pk for c in certifications]
    )
    for certification in certifications:
        verification = active.get(certification.pk)
        certification.verification = (
            verification_badge(verification.level, verification.verified_at)
            if verification
            else None
        )
    return certifications


def _self_declared_section(profile):
    return {
        "source": EvidenceSource.SELF_DECLARED,
        "source_label": EvidenceSource.LABELS[EvidenceSource.SELF_DECLARED],
        "headline": profile.headline,
        "about": profile.about,
        "country": profile.country,
        "city": profile.city,
        "linkedin_url": profile.linkedin_url,
        "github_url": profile.github_url,
        "portfolio_url": profile.portfolio_url,
        "profile_completeness": profile.profile_completeness(),
        "skills": [
            {"name": s.skill.name, "proficiency": s.get_proficiency_display()}
            for s in profile.skills.all()
        ],
        "education": list(profile.education.all()),
        "projects": list(profile.projects.all()),
        "experiences": list(profile.experiences.all()),
        "certifications": _certifications_with_verification(profile),
    }


def _scope_to_employer(queryset, is_owner, employer_scope, employer_field):
    """The one place the "who gets to see this section" rule is applied,
    used by every platform-recorded/employer-provided section below —
    deliberately never inlined per-call, after a real bug (caught by
    students/test_evidence.py, not shipped) where a bare `if employer_scope
    is not None` silently treated "anonymous/unrelated viewer" the same as
    "owner, no restriction" (both had `employer_scope = None`, but need
    opposite behavior). The three cases:

      - `is_owner=True`  -> no filter at all, the student sees everything
        across every employer they've ever worked with.
      - `employer_scope` is a real `Employer` -> filtered to that
        employer's own opportunities only.
      - neither -> `.none()`, explicitly — an anonymous visitor or an
        unrelated employer/student sees zero rows here, never "everything
        because the filter didn't apply."."""
    if is_owner:
        return queryset
    if employer_scope is not None:
        return queryset.filter(**{employer_field: employer_scope})
    return queryset.none()


def _assessment_evidence(student, is_owner, employer_scope):
    """Only fully graded attempts — `graded_at is None` means still
    in-progress or awaiting manual review, which is not completed
    evidence yet (see the Phase 3.0 brief's explicit "incomplete
    assessment attempts excluded" requirement)."""
    queryset = AssessmentAttempt.objects.filter(student=student, graded_at__isnull=False)
    queryset = _scope_to_employer(
        queryset, is_owner, employer_scope, "assessment__opportunity__employer"
    )
    queryset = queryset.select_related(
        "assessment", "assessment__opportunity", "assessment__opportunity__employer"
    ).prefetch_related("assessment__skills")

    attempts = list(queryset.order_by("-graded_at"))
    active_verifications = active_verifications_by_source_id(
        VerificationSourceType.ASSESSMENT_ATTEMPT, [a.pk for a in attempts]
    )

    cards = []
    for attempt in attempts:
        cards.append(
            {
                "source": EvidenceSource.PLATFORM_RECORDED,
                "source_label": EvidenceSource.LABELS[EvidenceSource.PLATFORM_RECORDED],
                **_verification_fields(
                    VerificationLevel.PLATFORM_RECORDED, active_verifications.get(attempt.pk)
                ),
                "id": attempt.pk,
                "title": attempt.assessment.title,
                "opportunity_title": attempt.assessment.opportunity.title,
                "employer_name": attempt.assessment.opportunity.employer.name,
                "completed_at": attempt.graded_at,
                "score": attempt.score,
                "max_score": attempt.max_score,
                "percentage": attempt.percentage,
                "passed": attempt.passed,
                "status_label": attempt.display_status,
                "skills": [s.name for s in attempt.assessment.skills.all()],
            }
        )
    return cards


def _experience_evidence(student, is_owner, employer_scope):
    """Only `COMPLETED` participations — never `accepted`/`in_progress`
    (still underway) and never `withdrawn`/`cancelled` (never finished).
    Phase 2.8's own completion action is the sole authority for what
    "completed" means; nothing here recomputes or second-guesses it."""
    queryset = ExperienceParticipation.objects.filter(
        student=student, status=ExperienceParticipation.Status.COMPLETED
    )
    queryset = _scope_to_employer(queryset, is_owner, employer_scope, "opportunity__employer")
    queryset = queryset.select_related("opportunity", "opportunity__employer").prefetch_related(
        "opportunity__experience_tasks__skills"
    )
    participations = list(queryset.order_by("-completed_at"))

    submitted_counts = _submitted_task_counts([p.pk for p in participations])
    active_verifications = active_verifications_by_source_id(
        VerificationSourceType.EXPERIENCE_PARTICIPATION, [p.pk for p in participations]
    )

    cards = []
    for participation in participations:
        cards.append(
            {
                "source": EvidenceSource.PLATFORM_RECORDED,
                "source_label": EvidenceSource.LABELS[EvidenceSource.PLATFORM_RECORDED],
                **_verification_fields(
                    VerificationLevel.PLATFORM_RECORDED,
                    active_verifications.get(participation.pk),
                ),
                "id": participation.pk,
                "title": participation.opportunity.title,
                "employer_name": participation.opportunity.employer.name,
                "started_at": participation.started_at,
                "completed_at": participation.completed_at,
                "duration_weeks": participation.opportunity.duration_weeks,
                "task_count": participation.opportunity.experience_tasks.count(),
                "submitted_task_count": submitted_counts.get(participation.pk, 0),
                "skills": [s.name for s in participation.demonstrated_skills()],
            }
        )
    return cards, participations


def _submitted_task_counts(participation_ids):
    """One grouped-count query across every relevant participation, not
    one `.count()` per card — same pattern as
    employers/web_views.py::_employer_application_counts."""
    if not participation_ids:
        return {}
    rows = (
        TaskSubmission.objects.filter(participation_id__in=participation_ids, is_submitted=True)
        .values("participation_id")
        .annotate(count=Count("id"))
    )
    return {row["participation_id"]: row["count"] for row in rows}


def _work_sample_evidence(completed_participations):
    """Reuses `TaskSubmission` directly — no second work-sample model.
    Scoped to *completed* participations only, the same completed set
    already resolved for the "Real-World Experience" section — a
    submission from a still-in-progress experience isn't finished
    evidence yet, even if that one task happens to be submitted. Draft
    (`is_submitted=False`) rows are excluded unconditionally."""
    if not completed_participations:
        return []
    submissions = list(
        TaskSubmission.objects.filter(participation__in=completed_participations, is_submitted=True)
        .select_related("task", "participation", "participation__opportunity")
        .prefetch_related("task__skills")
        .order_by("-submitted_at")
    )
    active_verifications = active_verifications_by_source_id(
        VerificationSourceType.TASK_SUBMISSION, [s.pk for s in submissions]
    )
    return [
        {
            "source": EvidenceSource.PLATFORM_RECORDED,
            "source_label": EvidenceSource.LABELS[EvidenceSource.PLATFORM_RECORDED],
            **_verification_fields(
                VerificationLevel.PLATFORM_RECORDED, active_verifications.get(submission.pk)
            ),
            "id": submission.pk,
            "task_title": submission.task.title,
            "experience_title": submission.participation.opportunity.title,
            # Added for Phase 3.2's evidence-to-requirement matching
            # (students/intelligence.py) — the task's own tagged skills,
            # not the whole experience's aggregate skill list, so a
            # submission only counts as evidence for the skill(s) its own
            # task actually relates to.
            "skills": [s.name for s in submission.task.skills.all()],
            "submitted_at": submission.submitted_at,
            "text_response": submission.text_response,
            "link_url": submission.link_url,
            "reviewed": submission.reviewed,
        }
        for submission in submissions
    ]


def _evaluation_evidence(student, is_owner, employer_scope):
    """Only `SUBMITTED` evaluations — a `draft` is never evidence, and
    (per Phase 2.9) never mutates once submitted, so this list is stable
    history, not a snapshot that could later change under the reader. Its
    verification floor is EMPLOYER_CONFIRMED, not PLATFORM_RECORDED — a
    submitted evaluation already *is* the employer's own confirmed
    judgment by construction (see the Phase 3.1 brief's Level 3 example:
    "employer evaluated the student's performance"), so no separate
    EvidenceVerification row is ever created for one at that level; only
    staff independently verifying it (unusual, but structurally supported
    for consistency) would ever attach a real row here."""
    queryset = ExperienceEvaluation.objects.filter(
        participation__student=student, status=ExperienceEvaluation.Status.SUBMITTED
    )
    queryset = _scope_to_employer(
        queryset, is_owner, employer_scope, "participation__opportunity__employer"
    )
    queryset = queryset.select_related(
        "participation", "participation__opportunity", "participation__opportunity__employer"
    ).prefetch_related("skill_evaluations__skill")

    evaluations = list(queryset.order_by("-submitted_at"))
    active_verifications = active_verifications_by_source_id(
        VerificationSourceType.EXPERIENCE_EVALUATION, [e.pk for e in evaluations]
    )

    cards = []
    for evaluation in evaluations:
        cards.append(
            {
                "source": EvidenceSource.EMPLOYER_PROVIDED,
                "source_label": EvidenceSource.LABELS[EvidenceSource.EMPLOYER_PROVIDED],
                **_verification_fields(
                    VerificationLevel.EMPLOYER_CONFIRMED, active_verifications.get(evaluation.pk)
                ),
                "id": evaluation.pk,
                "experience_title": evaluation.participation.opportunity.title,
                "employer_name": evaluation.participation.opportunity.employer.name,
                "submitted_at": evaluation.submitted_at,
                "overall_performance": evaluation.overall_performance,
                "strengths": evaluation.strengths,
                "areas_for_improvement": evaluation.areas_for_improvement,
                "overall_comments": evaluation.overall_comments,
                "would_work_again": evaluation.would_work_again,
                "would_consider_hiring": evaluation.would_consider_hiring,
                "skill_feedback": [
                    {"skill": sr.skill.name, "rating": sr.rating}
                    for sr in evaluation.skill_evaluations.all()
                ],
            }
        )
    return cards


def _summary(assessments, experiences, work_samples, evaluations):
    """Deliberately computed from the *same* already-scoped lists passed
    in — never a separate, wider query — so the summary can never claim
    a number larger than what's actually shown below it. No synthetic
    score of any kind is computed here; every field is a plain count or
    sum of real values. `submitted_task_count` and the "work samples"
    count are the same underlying measurement (a submitted TaskSubmission
    *is* a work sample) — both are exposed since the Phase 3.0 brief
    lists them as separate summary lines, but they will always be equal
    in this data model; see ARCHITECTURE.md.

    Deliberately excludes any notion of total "hours" —
    `Opportunity.weekly_hours_estimate` is an employer's estimate set at
    posting time, not an actually recorded hours-worked figure, so
    summing it into a headline number would misrepresent an estimate as
    fact. `total_experience_duration_weeks` is included because
    `duration_weeks` is at least a real, employer-entered planning value
    tied to the opportunity, not a runtime estimate."""
    skill_names = set()
    for card in assessments + experiences:
        skill_names.update(card["skills"])
    for card in evaluations:
        skill_names.update(item["skill"] for item in card["skill_feedback"])

    duration_weeks = [c["duration_weeks"] for c in experiences if c["duration_weeks"] is not None]

    return {
        "completed_experience_count": len(experiences),
        "submitted_task_count": len(work_samples),
        "completed_assessment_count": len(assessments),
        "employer_evaluation_count": len(evaluations),
        "evidence_skill_count": len(skill_names),
        "total_experience_duration_weeks": sum(duration_weeks) if duration_weeks else None,
    }


def build_evidence_profile(profile_owner, viewer_user):
    """Returns the full evidence-profile dict, or `None` if `viewer_user`
    is not permitted to see this student's evidence profile at all —
    callers should treat `None` exactly like `Http404`/404, never
    confirming a private profile's existence (same convention as every
    other student-profile-adjacent view in this codebase)."""
    profile = getattr(profile_owner, "student_profile", None)
    if profile is None:
        return None
    if not can_view_evidence_profile(profile_owner, profile, viewer_user):
        return None

    is_owner = (
        viewer_user is not None
        and viewer_user.is_authenticated
        and viewer_user.id == profile_owner.id
    )
    # `employer_scope` only matters when `is_owner` is False — see
    # `_scope_to_employer`'s docstring for why these can't be collapsed
    # into one "None means no restriction" flag. A non-owner who isn't a
    # real employer (anonymous, another student, or an employer with no
    # relationship to this student) gets `.none()` for every
    # platform-recorded/employer-provided section, regardless of what
    # `employer_scope` happens to be.
    employer_scope = _employer_for(viewer_user)

    assessments = _assessment_evidence(profile_owner, is_owner, employer_scope)
    experiences, completed_participations = _experience_evidence(
        profile_owner, is_owner, employer_scope
    )
    work_samples = _work_sample_evidence(completed_participations)
    evaluations = _evaluation_evidence(profile_owner, is_owner, employer_scope)

    return {
        "is_owner": is_owner,
        "profile": _self_declared_section(profile),
        "assessments": assessments,
        "experiences": experiences,
        "work_samples": work_samples,
        "evaluations": evaluations,
        "summary": _summary(assessments, experiences, work_samples, evaluations),
    }
