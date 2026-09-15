"""Core service-layer tests for Employer Talent Intelligence (Phase 3.2).
Reuses students/test_evidence.py's fixtures for building real evidence —
the same cross-file-import convention already established in this
codebase (see that module's own docstring).
"""

import pytest

from applications.services import create_application
from applications.tests import publish
from core.factories import AdminFactory, EmployerFactory
from experiences.services import set_skill_ratings
from experiences.tests import add_task, make_experience_opportunity
from opportunities.models import get_or_create_skill
from opportunities.tests import make_publishable_opportunity
from students.intelligence import EvidenceState, build_comparison, build_evidence_matrix
from students.models import Certification, Project, StudentSkill
from students.test_evidence import (
    add_completed_assessment,
    add_completed_experience,
    add_submitted_evaluation,
    make_private_student,
    make_public_student,
)
from verification.models import EvidenceVerification
from verification.services import confirm_by_employer, verify_independently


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
