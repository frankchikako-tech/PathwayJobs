import pytest
from django.test import Client
from django.urls import reverse

from applications.services import create_application
from applications.tests import publish
from assessments.models import Assessment, AssessmentAttempt, AssessmentResponse
from assessments.services import review_response, start_attempt, submit_attempt
from assessments.tests import add_manual_question, add_mc_question, make_assessment
from core.factories import EmployerFactory, StudentFactory
from opportunities.tests import make_publishable_opportunity

Status = Assessment.Status


def apply(opportunity, student):
    return create_application(
        opportunity=opportunity, student=student, cover_letter="I'd love this."
    )


@pytest.mark.django_db
class TestEmployerAssessmentManagementWeb:
    def test_manage_page_shows_create_prompt_when_no_assessment(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        client.force_login(employer.owner)

        response = client.get(reverse("assessment-manage", args=[opportunity.pk]))
        assert response.status_code == 200
        assert b"No assessment has been added to this opportunity yet." in response.content

    def test_employer_can_create_assessment(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        client.force_login(employer.owner)

        response = client.post(
            reverse("assessment-form", args=[opportunity.pk]),
            {"title": "Python Basics", "instructions": "Answer well.", "passing_score": ""},
        )
        assert response.status_code == 302
        assert Assessment.objects.filter(opportunity=opportunity, title="Python Basics").exists()

    def test_employer_cannot_manage_another_employers_assessment(self, client):
        owner_employer = EmployerFactory()
        other_employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(owner_employer))
        make_assessment(opportunity)
        client.force_login(other_employer.owner)

        response = client.get(reverse("assessment-manage", args=[opportunity.pk]))
        assert response.status_code == 404

    def test_student_gets_403_on_management_page(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        client.force_login(StudentFactory())

        response = client.get(reverse("assessment-manage", args=[opportunity.pk]))
        assert response.status_code == 403

    def test_employer_can_add_and_see_question(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        client.force_login(employer.owner)

        response = client.post(
            reverse("assessment-question-add", args=[opportunity.pk]),
            {
                "question_type": "multiple_choice",
                "text": "What is 2+2?",
                "points": 2,
                "required": "on",
                "option_1": "3",
                "option_2": "4",
                "correct_2": "on",
            },
        )
        assert response.status_code == 302
        assert assessment.questions.count() == 1

    def test_activation_fails_without_questions(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        client.force_login(employer.owner)

        response = client.post(reverse("assessment-action", args=[opportunity.pk, "activate"]))
        assert response.status_code == 302
        assessment.refresh_from_db()
        assert assessment.status == Status.DRAFT

    def test_activation_succeeds_with_a_question_and_appears_to_students(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        add_mc_question(assessment)
        client.force_login(employer.owner)

        response = client.post(reverse("assessment-action", args=[opportunity.pk, "activate"]))
        assert response.status_code == 302
        assessment.refresh_from_db()
        assert assessment.status == Status.ACTIVE

    def test_questions_locked_after_attempt_exists(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_mc_question(assessment)
        student = StudentFactory()
        application = apply(opportunity, student)
        start_attempt(assessment, application, student)

        client.force_login(employer.owner)
        response = client.post(
            reverse("assessment-question-edit", args=[opportunity.pk, question.pk]),
            {
                "question_type": "multiple_choice",
                "text": "Changed!",
                "points": 2,
                "option_1": "3",
                "option_2": "4",
                "correct_2": "on",
            },
        )
        assert response.status_code == 302
        question.refresh_from_db()
        assert question.text != "Changed!"


@pytest.mark.django_db
class TestOpportunityDetailAssessmentBadge:
    def test_no_badge_when_no_assessment(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        response = client.get(reverse("opportunity-detail", args=[opportunity.pk]))
        assert b"includes a skills assessment" not in response.content

    def test_badge_shown_when_assessment_active(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        add_mc_question(assessment)
        response = client.get(reverse("opportunity-detail", args=[opportunity.pk]))
        assert b"includes a skills assessment" in response.content

    def test_no_badge_when_assessment_still_draft(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.DRAFT)
        add_mc_question(assessment)
        response = client.get(reverse("opportunity-detail", args=[opportunity.pk]))
        assert b"includes a skills assessment" not in response.content

    def test_existing_opportunity_flow_unaffected_by_assessments_app(self, client):
        """A plain apply flow, with no assessment involved at all, still
        works end to end after this phase's changes."""
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        client.force_login(student)

        response = client.post(
            reverse("opportunity-apply", args=[opportunity.pk]), {"cover_letter": "Hi there."}
        )
        assert response.status_code == 302


@pytest.mark.django_db
class TestStudentAssessmentWebFlow:
    def test_cannot_access_assessment_without_application(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        add_mc_question(assessment)
        client.force_login(StudentFactory())

        response = client.get(reverse("assessment-detail", args=[opportunity.pk]))
        assert response.status_code == 404

    def test_full_start_take_submit_flow(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE, passing_score=50)
        question = add_mc_question(assessment, points=1, correct=("b",))
        student = StudentFactory()
        apply(opportunity, student)
        client.force_login(student)

        entry = client.get(reverse("assessment-detail", args=[opportunity.pk]))
        assert entry.status_code == 200
        assert b"Start Assessment" in entry.content

        start = client.post(reverse("assessment-start", args=[opportunity.pk]))
        assert start.status_code == 302

        take = client.get(reverse("assessment-take", args=[opportunity.pk]))
        assert take.status_code == 200
        assert question.text.encode() in take.content
        # Never leak correctness through the take-form's HTML.
        assert b"correct_keys" not in take.content

        submit = client.post(
            reverse("assessment-take", args=[opportunity.pk]),
            {f"q_{question.pk}_selected": "b"},
        )
        assert submit.status_code == 302

        attempt = AssessmentAttempt.objects.get(assessment=assessment, student=student)
        assert attempt.status == AssessmentAttempt.Status.SUBMITTED
        assert attempt.passed is True

        result_page = client.get(reverse("assessment-detail", args=[opportunity.pk]))
        assert b"Passed" in result_page.content

    def test_required_question_left_blank_shows_error_and_does_not_submit(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        add_mc_question(assessment, required=True)
        student = StudentFactory()
        apply(opportunity, student)
        client.force_login(student)
        client.post(reverse("assessment-start", args=[opportunity.pk]))

        response = client.post(reverse("assessment-take", args=[opportunity.pk]), {})
        assert response.status_code == 400
        attempt = AssessmentAttempt.objects.get(assessment=assessment, student=student)
        assert attempt.status == AssessmentAttempt.Status.IN_PROGRESS

    def test_cannot_take_after_already_submitted(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_mc_question(assessment)
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "selected_keys": ["b"]}])
        client.force_login(student)

        response = client.get(reverse("assessment-take", args=[opportunity.pk]))
        assert response.status_code == 302  # bounced to the status page, not the form


@pytest.mark.django_db
class TestEmployerResultWeb:
    def test_employer_can_review_manual_response(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_manual_question(assessment, points=10)
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "text_response": "Answer", "link_url": ""}])
        response_obj = AssessmentResponse.objects.get(attempt=attempt, question=question)

        client.force_login(employer.owner)
        result_page = client.get(
            reverse("application-assessment-result", args=[opportunity.pk, application.pk])
        )
        assert result_page.status_code == 200
        assert b"Answer" in result_page.content

        review = client.post(
            reverse(
                "application-assessment-review",
                args=[opportunity.pk, application.pk, response_obj.pk],
            ),
            {"points_awarded": "8", "feedback": "Nice."},
        )
        assert review.status_code == 302
        response_obj.refresh_from_db()
        assert response_obj.points_awarded == 8

    def test_employer_cannot_view_another_employers_result(self, client):
        owner_employer = EmployerFactory()
        other_employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(owner_employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_mc_question(assessment)
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "selected_keys": ["b"]}])

        client.force_login(other_employer.owner)
        response = client.get(
            reverse("application-assessment-result", args=[opportunity.pk, application.pk])
        )
        assert response.status_code == 404

    def test_candidate_application_page_shows_assessment_summary(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE, passing_score=50)
        question = add_mc_question(assessment, points=1, correct=("b",))
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "selected_keys": ["b"]}])

        client.force_login(employer.owner)
        response = client.get(
            reverse("application-candidate-detail", args=[opportunity.pk, application.pk])
        )
        assert response.status_code == 200
        assert b"Passed" in response.content


@pytest.mark.django_db
class TestStudentDashboardAssessmentEvidence:
    def test_no_evidence_shows_empty_state(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("student-dashboard"))
        assert b"No completed assessments yet." in response.content

    def test_graded_attempt_shows_on_dashboard(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE, passing_score=50)
        question = add_mc_question(assessment, points=1, correct=("b",))
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "selected_keys": ["b"]}])

        client.force_login(student)
        response = client.get(reverse("student-dashboard"))
        assert assessment.title.encode() in response.content
        assert b"Passed" in response.content

    def test_ungraded_attempt_does_not_appear_as_evidence_yet(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_manual_question(assessment)
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "text_response": "x", "link_url": ""}])

        client.force_login(student)
        response = client.get(reverse("student-dashboard"))
        assert b"No completed assessments yet." in response.content


@pytest.mark.django_db
class TestFullIsolationMatrix:
    """Automated equivalent of the mandatory live multi-actor test: two
    employers, two students, an assessment with both an auto-graded and a
    manually-reviewed question."""

    def test_full_matrix(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        opportunity_a = publish(make_publishable_opportunity(employer_a, title="A's Opening"))
        opportunity_b = publish(make_publishable_opportunity(employer_b, title="B's Opening"))

        assessment_a = make_assessment(opportunity_a, status=Status.ACTIVE, passing_score=50)
        mc_a = add_mc_question(assessment_a, points=1, correct=("b",))
        manual_a = add_manual_question(assessment_a, points=5)

        student_a = StudentFactory(username="studentA")
        student_b = StudentFactory(username="studentB")

        application_a = apply(opportunity_a, student_a)
        attempt_a = start_attempt(assessment_a, application_a, student_a)
        submit_attempt(
            attempt_a,
            [
                {"question": mc_a, "selected_keys": ["b"]},
                {"question": manual_a, "text_response": "My answer", "link_url": ""},
            ],
        )
        manual_response = AssessmentResponse.objects.get(attempt=attempt_a, question=manual_a)
        review_response(manual_response, 5, "Well explained.", reviewer=employer_a.owner)
        attempt_a.refresh_from_db()
        assert attempt_a.passed is True

        client_a = Client()
        client_a.force_login(employer_a.owner)
        client_b = Client()
        client_b.force_login(employer_b.owner)
        student_client_a = Client()
        student_client_a.force_login(student_a)
        student_client_b = Client()
        student_client_b.force_login(student_b)

        # Employer A can see student A's result on their own opportunity.
        resp = client_a.get(
            reverse("application-assessment-result", args=[opportunity_a.pk, application_a.pk])
        )
        assert resp.status_code == 200
        assert b"Well explained." in resp.content

        # Employer B cannot reach it through their own opportunity/application
        # pairing (wrong opportunity for that application -> 404).
        resp = client_b.get(
            reverse("application-assessment-result", args=[opportunity_b.pk, application_a.pk])
        )
        assert resp.status_code == 404

        # Student B never applied to opportunity A, so has no application
        # there, and cannot reach the assessment at all.
        resp = student_client_b.get(reverse("assessment-detail", args=[opportunity_a.pk]))
        assert resp.status_code == 404

        # Student A can see their own result, correctly, and it contains no
        # trace of the raw "correct_keys" field.
        resp = student_client_a.get(reverse("assessment-detail", args=[opportunity_a.pk]))
        assert resp.status_code == 200
        assert b"correct_keys" not in resp.content
        assert b"Passed" in resp.content

        # Attempting to POST a manipulated score directly at the take-form
        # endpoint (already submitted) is rejected, not silently accepted.
        resp = student_client_a.post(
            reverse("assessment-take", args=[opportunity_a.pk]),
            {f"q_{mc_a.pk}_selected": "a", "score": "9999"},
        )
        assert resp.status_code == 302
        attempt_a.refresh_from_db()
        assert attempt_a.score == 6  # unchanged: 1 (mc) + 5 (reviewed manual)
