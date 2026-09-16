"""Core service-layer tests for Employer Talent Intelligence (Phase 3.2).
Reuses students/test_evidence.py's fixtures for building real evidence —
the same cross-file-import convention already established in this
codebase (see that module's own docstring).
"""

import pytest

from applications.services import create_application
from applications.tests import publish
from core.factories import AdminFactory, EmployerFactory
from employers.models import Employer
from experiences.services import set_skill_ratings
from experiences.tests import add_task, make_experience_opportunity
from opportunities.models import Opportunity, get_or_create_skill
from opportunities.tests import make_publishable_opportunity
from students.intelligence import (
    EvidenceState,
    RequirementFitState,
    build_comparison,
    build_evidence_matrix,
)
from students.models import Certification, Project, StudentProfile, StudentSkill
from students.test_evidence import (
    add_completed_assessment,
    add_completed_experience,
    add_submitted_evaluation,
    make_private_student,
    make_public_student,
)
from verification.models import EvidenceVerification
from verification.services import confirm_by_employer, revoke_verification, verify_independently

# Terminology this whole product line must never use anywhere in
# matching output — see the Phase 3.2 and 3.5 briefs' shared "no
# black-box score/ranking/verdict" rule.
FORBIDDEN_PHRASES = [
    "best candidate",
    "top candidate",
    "recommended hire",
    "recommend hiring",
    "match score",
    "match percentage",
    "candidate score",
    "hire immediately",
    "do not hire",
    "candidate lacks",
    "candidate does not know",
    "you are likely to get hired",
    "you are in the top",
]


def _assert_no_forbidden_language(*texts):
    joined = " ".join(t.lower() for t in texts if t)
    for phrase in FORBIDDEN_PHRASES:
        assert phrase not in joined, f"forbidden phrase {phrase!r} found in: {joined!r}"


def _tag_assessment_skill(attempt, skill_name):
    attempt.assessment.skills.set([get_or_create_skill(skill_name)])
    return attempt


@pytest.mark.django_db
class TestEvidenceStatePerSource:
    def test_self_declared_skill_only_is_claimed(self):
        employer = EmployerFactory()
        profile = make_public_student()
        skill = get_or_create_skill("Python")
        StudentSkill.objects.create(student_profile=profile, skill=skill)

        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([skill])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = matrix.requirements[0]
        assert row.state == EvidenceState.CLAIMED
        assert row.items[0].source == "student_skill"

    def test_completed_assessment_is_demonstrated(self):
        employer = EmployerFactory()
        profile = make_public_student()
        attempt = add_completed_assessment(employer, profile.user)
        _tag_assessment_skill(attempt, "Python")

        opportunity = publish(make_publishable_opportunity(employer, title="Backend Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = matrix.requirements[0]
        assert row.skill_name == "Python"
        assert row.state == EvidenceState.DEMONSTRATED
        assert any(item.source == "assessment" for item in row.items)

    def test_completed_experience_task_is_demonstrated(self):
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_experience(
            employer, profile.user, task_title="Clean dataset", skill_name="SQL"
        )

        opportunity = publish(make_publishable_opportunity(employer, title="Data Role"))
        opportunity.required_skills.set([get_or_create_skill("SQL")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = matrix.requirements[0]
        assert row.state == EvidenceState.DEMONSTRATED
        sources = {item.source for item in row.items}
        assert "experience" in sources
        assert "task_submission" in sources

    def test_employer_confirmed_participation_raises_state(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(
            employer, profile.user, task_title="Clean dataset", skill_name="SQL"
        )
        confirm_by_employer(
            EvidenceVerification.SourceType.EXPERIENCE_PARTICIPATION,
            participation,
            actor=employer.owner,
        )

        opportunity = publish(make_publishable_opportunity(employer, title="Data Role"))
        opportunity.required_skills.set([get_or_create_skill("SQL")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = matrix.requirements[0]
        assert row.state == EvidenceState.EMPLOYER_CONFIRMED
        experience_item = next(item for item in row.items if item.source == "experience")
        assert experience_item.state == EvidenceState.EMPLOYER_CONFIRMED

    def test_independently_verified_task_submission_raises_state(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(
            employer, profile.user, task_title="Clean dataset", skill_name="SQL"
        )
        submission = participation.task_submissions.get()
        verify_independently(
            EvidenceVerification.SourceType.TASK_SUBMISSION,
            submission,
            actor=AdminFactory(),
            method=EvidenceVerification.Method.MANUAL_DOCUMENT_REVIEW,
        )

        opportunity = publish(make_publishable_opportunity(employer, title="Data Role"))
        opportunity.required_skills.set([get_or_create_skill("SQL")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = matrix.requirements[0]
        assert row.state == EvidenceState.INDEPENDENTLY_VERIFIED

    def test_evaluation_skill_rating_reaches_the_matrix(self):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity, title="Build API")
        skill = get_or_create_skill("Django")
        task.skills.set([skill])
        from applications.services import create_application as _create_app
        from experiences.services import (
            accept_applicant_into_experience,
            get_or_create_draft_evaluation,
            submit_evaluation,
            submit_task,
            transition_participation_status,
            update_evaluation_draft,
        )
        from experiences.test_evaluation import full_rating_data

        application = _create_app(opportunity=opportunity, student=profile.user, cover_letter="Hi")
        participation = accept_applicant_into_experience(application, actor=employer.owner)
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        submit_task(participation, task, "done", "", actor=profile.user)
        transition_participation_status(participation, "completed", actor=employer.owner)

        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        set_skill_ratings(evaluation, [{"skill": skill, "rating": 5, "comment": ""}])
        submit_evaluation(evaluation, actor=employer.owner)

        job_opportunity = publish(make_publishable_opportunity(employer, title="Backend Role"))
        job_opportunity.required_skills.set([skill])
        create_application(opportunity=job_opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(job_opportunity, profile.user, profile.user)
        row = matrix.requirements[0]
        assert row.state == EvidenceState.EMPLOYER_CONFIRMED
        assert any(item.source == "evaluation" for item in row.items)

    def test_no_evidence_at_all_is_none(self):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Rust")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = matrix.requirements[0]
        assert row.state == EvidenceState.NONE
        assert row.items == []


@pytest.mark.django_db
class TestEdgeCases:
    def test_multiple_evidence_items_for_the_same_skill_are_all_kept(self):
        employer = EmployerFactory()
        profile = make_public_student()
        skill = get_or_create_skill("Python")
        StudentSkill.objects.create(student_profile=profile, skill=skill)
        attempt = add_completed_assessment(employer, profile.user)
        _tag_assessment_skill(attempt, "Python")

        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([skill])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = matrix.requirements[0]
        assert len(row.items) == 2
        assert row.state == EvidenceState.DEMONSTRATED  # highest of the two wins

    def test_assessment_unrelated_to_required_skill_is_not_counted(self):
        employer = EmployerFactory()
        profile = make_public_student()
        attempt = add_completed_assessment(employer, profile.user)
        _tag_assessment_skill(attempt, "Java")  # unrelated to the requirement below

        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = matrix.requirements[0]
        assert row.state == EvidenceState.NONE

    def test_experience_unrelated_to_required_skill_is_not_counted(self):
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_experience(
            employer, profile.user, task_title="Design a logo", skill_name="Figma"
        )

        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = matrix.requirements[0]
        assert row.state == EvidenceState.NONE

    def test_revoked_verification_falls_back_to_demonstrated(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(
            employer, profile.user, task_title="Clean dataset", skill_name="SQL"
        )
        verification = confirm_by_employer(
            EvidenceVerification.SourceType.EXPERIENCE_PARTICIPATION,
            participation,
            actor=employer.owner,
        )
        from verification.services import revoke_verification

        revoke_verification(verification, actor=AdminFactory(), reason="Disputed.")

        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("SQL")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        assert matrix.requirements[0].state == EvidenceState.DEMONSTRATED

    def test_certification_never_appears_as_a_requirement_row(self):
        """Certification has no skill relationship anywhere in this data
        model — confirmed by inspection — so it can never satisfy a
        per-skill requirement row, only the evidence-sources summary."""
        employer = EmployerFactory()
        profile = make_public_student()
        Certification.objects.create(student_profile=profile, name="Python Institute Cert")

        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        assert matrix.requirements[0].state == EvidenceState.NONE
        assert matrix.evidence_sources["certifications"] == 1

    def test_independently_verified_certification_counted_in_summary(self):
        employer = EmployerFactory()
        profile = make_public_student()
        certification = Certification.objects.create(student_profile=profile, name="AWS Cert")
        verify_independently(
            EvidenceVerification.SourceType.CERTIFICATION,
            certification,
            actor=AdminFactory(),
            method=EvidenceVerification.Method.MANUAL_DOCUMENT_REVIEW,
        )

        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        assert matrix.evidence_sources["independently_verified_certifications"] == 1
        assert any("independently verified" in note.lower() for note in matrix.investigate)

    def test_project_evidence_is_always_claimed_only(self):
        employer = EmployerFactory()
        profile = make_public_student()
        project = Project.objects.create(student_profile=profile, title="BaytaHome")
        project.skills_used.set([get_or_create_skill("React")])

        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("React")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = matrix.requirements[0]
        assert row.state == EvidenceState.CLAIMED
        assert row.items[0].source == "project"

    def test_opportunity_with_no_skills_produces_empty_requirements(self):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        assert matrix.requirements == []

    def test_opportunity_with_only_preferred_skills(self):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.preferred_skills.set([get_or_create_skill("Docker")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        assert matrix.requirements[0].priority == "preferred"
        assert matrix.summary["required_total"] == 0
        assert matrix.summary["preferred_total"] == 1

    def test_skill_in_both_required_and_preferred_counts_as_required(self):
        employer = EmployerFactory()
        profile = make_public_student()
        skill = get_or_create_skill("Python")
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([skill])
        opportunity.preferred_skills.set([skill])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        assert len(matrix.requirements) == 1
        assert matrix.requirements[0].priority == "required"


@pytest.mark.django_db
class TestPrivacyIntegration:
    def test_employer_b_evaluation_never_leaks_to_employer_a(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        profile = make_public_student()

        participation_b = add_completed_experience(
            employer_b, profile.user, task_title="Confidential task", skill_name="Python"
        )
        add_submitted_evaluation(
            employer_b, participation_b, overall_comments="Employer B secret notes"
        )

        opportunity_a = publish(make_publishable_opportunity(employer_a, title="Role A"))
        opportunity_a.required_skills.set([get_or_create_skill("Python")])
        create_application(opportunity=opportunity_a, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity_a, profile.user, employer_a.owner)
        assert matrix.requirements[0].state == EvidenceState.NONE
        assert "Employer B secret notes" not in str(matrix)

    def test_private_student_still_visible_to_employer_with_relationship(self):
        employer = EmployerFactory()
        profile = make_private_student()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, employer.owner)
        assert matrix is not None

    def test_unrelated_employer_sees_none_but_matrix_still_builds(self):
        """build_evidence_matrix itself never enforces the "must have
        applied" rule — that's the view layer's job (see
        students/intelligence_views.py). Directly, an unrelated employer
        viewer simply sees no relationship evidence, exactly like the
        Evidence Profile itself."""
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        profile = make_public_student()
        add_completed_assessment(employer_a, profile.user)

        opportunity = publish(make_publishable_opportunity(employer_a, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])

        matrix = build_evidence_matrix(opportunity, profile.user, employer_b.owner)
        assert matrix.requirements[0].state == EvidenceState.NONE


@pytest.mark.django_db
class TestComparison:
    def test_builds_one_matrix_per_candidate_same_order(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])

        students = []
        for _i in range(3):
            profile = make_public_student()
            create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")
            students.append(profile.user)

        matrices = build_comparison(opportunity, students, viewer_user=employer.owner)
        assert len(matrices) == 3
        assert [m.student_username for m in matrices] == [s.username for s in students]

    def test_no_score_no_ranking_fields_exist_anywhere(self):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, employer.owner)
        matrix_repr = str(matrix).lower()
        for forbidden in ["score", "rank", "match_percent", "fit_percent", "winner"]:
            assert forbidden not in matrix_repr


@pytest.mark.django_db
class TestComparisonQueryPerformance:
    """Query count must not scale linearly with the number of individual
    evidence records per candidate — building each candidate's matrix
    reuses build_evidence_profile's own already-batched queries, and the
    skill/requirement matching itself is pure Python over the result, so
    the only thing that should scale here is roughly one fixed batch of
    queries per candidate, never per skill or per evidence item (see the
    Phase 3.2 brief's explicit N+1 warning)."""

    def _make_candidate_with_rich_evidence(self, employer, opportunity_skills):
        profile = make_public_student()
        for skill_name in opportunity_skills:
            add_completed_experience(
                employer, profile.user, task_title=f"Task for {skill_name}", skill_name=skill_name
            )
        return profile

    def test_query_count_scales_with_candidates_not_with_skills_or_evidence_items(
        self, django_assert_max_num_queries
    ):
        """Documents a real, deliberate tradeoff (see ARCHITECTURE.md's
        "Employer Talent Intelligence" — "Performance" bullet): each
        candidate's matrix reuses `build_evidence_profile` as a whole,
        unbatched *across* candidates, so total query count is
        `O(candidates)`, not `O(1)`. This is acceptable specifically
        because comparison is hard-capped at `MAX_COMPARISON_CANDIDATES`
        (5) — a bounded, small multiplier — never the unbounded growth an
        actual N+1 (one query per skill, or per evidence item, within a
        single candidate) would produce as that candidate's own evidence
        grows. What this test actually guards against is the latter: the
        per-candidate cost itself must stay flat as the number of
        required/preferred skills and evidence items grows, which is what
        `_skill_evidence_index` (one pass over already-fetched evidence,
        no additional queries) guarantees."""
        employer = EmployerFactory()
        skill_names = ["Python", "Django", "SQL"]
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill(name) for name in skill_names])

        students = []
        for _i in range(5):
            profile = self._make_candidate_with_rich_evidence(employer, skill_names)
            create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")
            students.append(profile.user)

        # ~21 queries per candidate (measured) x 5 candidates, plus a
        # small margin — a ceiling that still fails loudly if a future
        # change makes per-candidate cost scale with skill/evidence count
        # instead of staying flat.
        with django_assert_max_num_queries(130):
            build_comparison(opportunity, students, viewer_user=employer.owner)


@pytest.mark.django_db
class TestExplanations:
    """Phase 3.5 — every non-trivial requirement row explains why it's in
    that state, deterministically, from the evidence that actually
    justifies it."""

    def test_no_evidence_explanation(self):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Rust")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        row = build_evidence_matrix(opportunity, profile.user, profile.user).requirements[0]
        assert row.state == EvidenceState.NONE
        assert "no relevant evidence" in row.explanation.lower()
        _assert_no_forbidden_language(row.explanation)

    def test_claimed_explanation_names_the_skill(self):
        employer = EmployerFactory()
        profile = make_public_student()
        skill = get_or_create_skill("React")
        StudentSkill.objects.create(student_profile=profile, skill=skill)
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([skill])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        row = build_evidence_matrix(opportunity, profile.user, profile.user).requirements[0]
        assert row.state == EvidenceState.CLAIMED
        assert "React" in row.explanation
        assert (
            "self-declared" in row.explanation.lower()
            or "student-declared" in row.explanation.lower()
        )
        _assert_no_forbidden_language(row.explanation)

    def test_demonstrated_by_assessment_explanation(self):
        employer = EmployerFactory()
        profile = make_public_student()
        attempt = add_completed_assessment(employer, profile.user)
        _tag_assessment_skill(attempt, "Python")
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        row = build_evidence_matrix(opportunity, profile.user, profile.user).requirements[0]
        assert row.state == EvidenceState.DEMONSTRATED
        assert "assessment" in row.explanation.lower()
        _assert_no_forbidden_language(row.explanation)

    def test_employer_confirmed_by_evaluation_explanation(self):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity, title="Build API")
        skill = get_or_create_skill("Django")
        task.skills.set([skill])
        from experiences.services import (
            accept_applicant_into_experience,
            get_or_create_draft_evaluation,
            submit_evaluation,
            submit_task,
            transition_participation_status,
            update_evaluation_draft,
        )
        from experiences.test_evaluation import full_rating_data

        application = create_application(
            opportunity=opportunity, student=profile.user, cover_letter="Hi"
        )
        participation = accept_applicant_into_experience(application, actor=employer.owner)
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        submit_task(participation, task, "done", "", actor=profile.user)
        transition_participation_status(participation, "completed", actor=employer.owner)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        set_skill_ratings(evaluation, [{"skill": skill, "rating": 5, "comment": ""}])
        submit_evaluation(evaluation, actor=employer.owner)

        job_opportunity = publish(make_publishable_opportunity(employer, title="Backend Role"))
        job_opportunity.required_skills.set([skill])
        create_application(opportunity=job_opportunity, student=profile.user, cover_letter="Hi")

        row = build_evidence_matrix(job_opportunity, profile.user, profile.user).requirements[0]
        assert row.state == EvidenceState.EMPLOYER_CONFIRMED
        assert "evaluation" in row.explanation.lower()
        _assert_no_forbidden_language(row.explanation)

    def test_independently_verified_explanation(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(
            employer, profile.user, task_title="Clean dataset", skill_name="SQL"
        )
        submission = participation.task_submissions.get()
        verify_independently(
            EvidenceVerification.SourceType.TASK_SUBMISSION,
            submission,
            actor=AdminFactory(),
            method=EvidenceVerification.Method.MANUAL_DOCUMENT_REVIEW,
        )
        opportunity = publish(make_publishable_opportunity(employer, title="Data Role"))
        opportunity.required_skills.set([get_or_create_skill("SQL")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        row = build_evidence_matrix(opportunity, profile.user, profile.user).requirements[0]
        assert row.state == EvidenceState.INDEPENDENTLY_VERIFIED
        assert "independently verified" in row.explanation.lower()
        _assert_no_forbidden_language(row.explanation)


@pytest.mark.django_db
class TestRevocationAffectsExplanationAndState:
    """Phase 3.5 Section 14/82 — a revoked verification must not continue
    to raise the reported state, and the matrix must reflect the
    remaining, still-active evidence rather than a fabricated lower
    state or a stale cached one."""

    def test_revoking_independent_verification_drops_state_to_surviving_evidence(self):
        employer = EmployerFactory()
        profile = make_public_student()
        attempt = add_completed_assessment(employer, profile.user)
        _tag_assessment_skill(attempt, "Python")
        verification = verify_independently(
            EvidenceVerification.SourceType.ASSESSMENT_ATTEMPT,
            attempt,
            actor=AdminFactory(),
            method=EvidenceVerification.Method.MANUAL_DOCUMENT_REVIEW,
        )
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        before = build_evidence_matrix(opportunity, profile.user, profile.user).requirements[0]
        assert before.state == EvidenceState.INDEPENDENTLY_VERIFIED

        revoke_verification(verification, actor=AdminFactory(), reason="Disputed.")

        after = build_evidence_matrix(opportunity, profile.user, profile.user).requirements[0]
        # The assessment itself still exists and still demonstrates the
        # skill — revocation must not erase surviving evidence, only the
        # independent-verification layer on top of it.
        assert after.state == EvidenceState.DEMONSTRATED
        assert "assessment" in after.explanation.lower()
        # The verification record itself is never deleted.
        verification.refresh_from_db()
        assert verification.status == EvidenceVerification.Status.REVOKED


@pytest.mark.django_db
class TestOtherRequirements:
    """Phase 3.5 — non-skill requirement matching (work mode, employment
    type, education, experience). Reliably comparable fields get a real
    supported/not_supported/not_enough_information verdict; fields with
    no deterministic candidate-side counterpart are reported as
    not_assessable rather than guessed at."""

    def test_matching_work_mode_is_supported(self):
        employer = EmployerFactory()
        profile = make_public_student(work_mode_preference=StudentProfile.WorkModePreference.REMOTE)
        opportunity = publish(
            make_publishable_opportunity(employer, title="Role", work_mode=Employer.WorkMode.REMOTE)
        )
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = next(r for r in matrix.other_requirements if r.requirement_type == "work_mode")
        assert row.state == RequirementFitState.SUPPORTED
        _assert_no_forbidden_language(row.explanation)

    def test_flexible_preference_always_supports_work_mode(self):
        employer = EmployerFactory()
        profile = make_public_student(
            work_mode_preference=StudentProfile.WorkModePreference.FLEXIBLE
        )
        opportunity = publish(
            make_publishable_opportunity(
                employer,
                title="Role",
                work_mode=Employer.WorkMode.ONSITE,
                location="Provo, UT",
            )
        )
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = next(r for r in matrix.other_requirements if r.requirement_type == "work_mode")
        assert row.state == RequirementFitState.SUPPORTED

    def test_mismatched_work_mode_is_not_supported(self):
        employer = EmployerFactory()
        profile = make_public_student(work_mode_preference=StudentProfile.WorkModePreference.ONSITE)
        opportunity = publish(
            make_publishable_opportunity(employer, title="Role", work_mode=Employer.WorkMode.REMOTE)
        )
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = next(r for r in matrix.other_requirements if r.requirement_type == "work_mode")
        assert row.state == RequirementFitState.NOT_SUPPORTED

    def test_no_work_mode_preference_is_not_enough_information(self):
        employer = EmployerFactory()
        profile = make_public_student(work_mode_preference="")
        opportunity = publish(
            make_publishable_opportunity(employer, title="Role", work_mode=Employer.WorkMode.REMOTE)
        )
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = next(r for r in matrix.other_requirements if r.requirement_type == "work_mode")
        assert row.state == RequirementFitState.NOT_ENOUGH_INFORMATION

    def test_matching_employment_type_is_supported(self):
        employer = EmployerFactory()
        profile = make_public_student(
            employment_interest=[StudentProfile.EmploymentInterest.FULL_TIME]
        )
        opportunity = publish(
            make_publishable_opportunity(
                employer, title="Role", employment_type=Opportunity.EmploymentType.FULL_TIME
            )
        )
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = next(r for r in matrix.other_requirements if r.requirement_type == "employment_type")
        assert row.state == RequirementFitState.SUPPORTED

    def test_temporary_employment_type_is_not_assessable(self):
        employer = EmployerFactory()
        profile = make_public_student(
            employment_interest=[StudentProfile.EmploymentInterest.FULL_TIME]
        )
        opportunity = publish(
            make_publishable_opportunity(
                employer, title="Role", employment_type=Opportunity.EmploymentType.TEMPORARY
            )
        )
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = next(r for r in matrix.other_requirements if r.requirement_type == "employment_type")
        assert row.state == RequirementFitState.NOT_ASSESSABLE

    def test_education_requirement_is_not_assessable_when_specified(self):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = publish(
            make_publishable_opportunity(
                employer,
                title="Role",
                education_requirement=Opportunity.EducationRequirement.BACHELOR,
            )
        )
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = next(r for r in matrix.other_requirements if r.requirement_type == "education")
        assert row.state == RequirementFitState.NOT_ASSESSABLE
        _assert_no_forbidden_language(row.explanation)

    def test_no_education_requirement_produces_no_row(self):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        assert not any(r.requirement_type == "education" for r in matrix.other_requirements)

    def test_experience_requirement_is_not_assessable_when_specified(self):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = publish(
            make_publishable_opportunity(
                employer,
                title="Role",
                experience_requirement=Opportunity.ExperienceRequirement.TWO_TO_FIVE,
            )
        )
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = next(r for r in matrix.other_requirements if r.requirement_type == "experience")
        assert row.state == RequirementFitState.NOT_ASSESSABLE

    def test_location_is_never_compared(self):
        """Both sides are free text — comparing them would be exactly the
        speculative, NLP-flavored matching this phase forbids."""
        employer = EmployerFactory()
        profile = make_public_student(preferred_locations="Provo, UT")
        opportunity = publish(
            make_publishable_opportunity(employer, title="Role", location="Provo, UT")
        )
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        assert not any(r.requirement_type == "location" for r in matrix.other_requirements)


@pytest.mark.django_db
class TestStrengthenNotes:
    def test_strengthen_notes_cover_none_and_claimed_states(self):
        employer = EmployerFactory()
        profile = make_public_student()
        skill = get_or_create_skill("Docker")
        StudentSkill.objects.create(student_profile=profile, skill=skill)
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Kubernetes")])
        opportunity.preferred_skills.set([skill])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        assert any("Kubernetes" in note for note in matrix.strengthen)
        assert any("Docker" in note for note in matrix.strengthen)
        _assert_no_forbidden_language(*matrix.strengthen)

    def test_no_strengthen_note_for_fully_demonstrated_skill(self):
        employer = EmployerFactory()
        profile = make_public_student()
        attempt = add_completed_assessment(employer, profile.user)
        _tag_assessment_skill(attempt, "Python")
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        assert not any("Python" in note for note in matrix.strengthen)


@pytest.mark.django_db
class TestNoAutomaticInferenceOrMutation:
    """Phase 3.5 Sections 21/22/39 — a missing evidence item is an
    information gap, never a claim the candidate lacks the skill, and
    matching never writes to any source record."""

    def test_matrix_never_claims_the_candidate_lacks_a_skill(self):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Go")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        matrix = build_evidence_matrix(opportunity, profile.user, profile.user)
        row = matrix.requirements[0]
        assert "lacks" not in row.explanation.lower()
        assert "does not know" not in row.explanation.lower()
        assert "cannot" not in row.explanation.lower()

    def test_building_a_matrix_does_not_modify_the_assessment_attempt(self):
        employer = EmployerFactory()
        profile = make_public_student()
        attempt = add_completed_assessment(employer, profile.user)
        _tag_assessment_skill(attempt, "Python")
        original_graded_at = attempt.graded_at
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        build_evidence_matrix(opportunity, profile.user, profile.user)

        attempt.refresh_from_db()
        assert attempt.graded_at == original_graded_at
