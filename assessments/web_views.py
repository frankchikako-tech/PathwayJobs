"""Server-rendered views for assessment management (employer-facing,
nested under their own opportunity) and assessment-taking (student-facing,
nested under the opportunity they applied to). Ownership follows the same
pattern used throughout opportunities/ and applications/: the employer
side always derives its Opportunity from request.user.employer_profile,
the student side always derives its Application from request.user —
never from an ID supplied by the client.
"""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from accounts.models import User
from applications.models import Application
from core.mixins import RoleRequiredMixin
from employers.web_views import EmployerRoleRequiredMixin
from opportunities.models import Opportunity

from .forms import AssessmentForm, AssessmentQuestionForm
from .models import Assessment, AssessmentAttempt, AssessmentQuestion, AssessmentResponse
from .services import (
    AlreadySubmittedError,
    InvalidAssessmentStateError,
    InvalidTransitionError,
    MissingRequiredAnswersError,
    NotActivatableError,
    NotEligibleForAssessmentError,
    QuestionsFrozenError,
    ensure_questions_editable,
    review_response,
    start_attempt,
    submit_attempt,
    transition_assessment_status,
)


class StudentRoleRequiredMixin(RoleRequiredMixin):
    required_role = User.Role.STUDENT


# --- Employer: assessment management ---


def _employer_owned_opportunity(request, pk):
    employer = getattr(request.user, "employer_profile", None)
    return get_object_or_404(Opportunity, pk=pk, employer=employer)


class AssessmentManageView(EmployerRoleRequiredMixin, View):
    """GET /opportunities/<pk>/assessment/ — the assessment's home page:
    overview, question list, activate/deactivate, or a prompt to create
    one if it doesn't exist yet. An opportunity without an assessment
    continues to work exactly as before — this page is purely additive."""

    def get(self, request, pk):
        opportunity = _employer_owned_opportunity(request, pk)
        assessment = Assessment.objects.filter(opportunity=opportunity).first()
        context = {"opportunity": opportunity, "assessment": assessment}
        if assessment is not None:
            context["questions"] = assessment.questions.all()
            context["missing_for_activation"] = assessment.missing_requirements_for_activation()
        return render(request, "assessments/manage.html", context)


class AssessmentFormView(EmployerRoleRequiredMixin, View):
    """GET/POST /opportunities/<pk>/assessment/edit/ — creates the
    assessment on first save, edits it thereafter. One form for both,
    same as OpportunityCreateView/OpportunityEditView being separate
    views but sharing OpportunityForm."""

    def get(self, request, pk):
        opportunity = _employer_owned_opportunity(request, pk)
        assessment = Assessment.objects.filter(opportunity=opportunity).first()
        form = AssessmentForm(instance=assessment)
        return render(
            request,
            "assessments/form.html",
            {"form": form, "opportunity": opportunity, "assessment": assessment},
        )

    def post(self, request, pk):
        opportunity = _employer_owned_opportunity(request, pk)
        assessment = Assessment.objects.filter(opportunity=opportunity).first()
        form = AssessmentForm(request.POST, instance=assessment)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.opportunity = opportunity
            obj.save()
            form.save_skills(obj)
            messages.success(request, "Assessment saved.")
            return redirect("assessment-manage", pk=opportunity.pk)
        return render(
            request,
            "assessments/form.html",
            {"form": form, "opportunity": opportunity, "assessment": assessment},
            status=400,
        )


class AssessmentActionView(EmployerRoleRequiredMixin, View):
    def post(self, request, pk, action):
        opportunity = _employer_owned_opportunity(request, pk)
        assessment = get_object_or_404(Assessment, opportunity=opportunity)
        target_status = {
            "activate": Assessment.Status.ACTIVE,
            "deactivate": Assessment.Status.INACTIVE,
        }.get(action)
        if target_status is None:
            messages.error(request, f"Unknown action '{action}'.")
        else:
            try:
                transition_assessment_status(assessment, target_status, actor=request.user)
                messages.success(
                    request, f"Assessment is now {assessment.get_status_display().lower()}."
                )
            except NotActivatableError as exc:
                messages.error(
                    request, "Cannot activate yet: " + " ".join(exc.missing_requirements)
                )
            except InvalidTransitionError as exc:
                messages.error(request, str(exc))
        return redirect("assessment-manage", pk=opportunity.pk)


class AssessmentQuestionCreateView(EmployerRoleRequiredMixin, View):
    def get(self, request, pk):
        opportunity = _employer_owned_opportunity(request, pk)
        assessment = get_object_or_404(Assessment, opportunity=opportunity)
        form = AssessmentQuestionForm()
        return render(
            request,
            "assessments/question_form.html",
            {"form": form, "opportunity": opportunity, "assessment": assessment, "question": None},
        )

    def post(self, request, pk):
        opportunity = _employer_owned_opportunity(request, pk)
        assessment = get_object_or_404(Assessment, opportunity=opportunity)
        try:
            ensure_questions_editable(assessment)
        except QuestionsFrozenError as exc:
            messages.error(request, str(exc))
            return redirect("assessment-manage", pk=opportunity.pk)
        form = AssessmentQuestionForm(request.POST)
        if form.is_valid():
            form.save(assessment)
            messages.success(request, "Question added.")
            return redirect("assessment-manage", pk=opportunity.pk)
        return render(
            request,
            "assessments/question_form.html",
            {"form": form, "opportunity": opportunity, "assessment": assessment, "question": None},
            status=400,
        )


class AssessmentQuestionEditView(EmployerRoleRequiredMixin, View):
    def _get(self, request, pk, q_pk):
        opportunity = _employer_owned_opportunity(request, pk)
        assessment = get_object_or_404(Assessment, opportunity=opportunity)
        question = get_object_or_404(AssessmentQuestion, pk=q_pk, assessment=assessment)
        return opportunity, assessment, question

    def get(self, request, pk, q_pk):
        opportunity, assessment, question = self._get(request, pk, q_pk)
        form = AssessmentQuestionForm(instance=question)
        return render(
            request,
            "assessments/question_form.html",
            {
                "form": form,
                "opportunity": opportunity,
                "assessment": assessment,
                "question": question,
            },
        )

    def post(self, request, pk, q_pk):
        opportunity, assessment, question = self._get(request, pk, q_pk)
        try:
            ensure_questions_editable(assessment)
        except QuestionsFrozenError as exc:
            messages.error(request, str(exc))
            return redirect("assessment-manage", pk=opportunity.pk)
        form = AssessmentQuestionForm(request.POST, instance=question)
        if form.is_valid():
            form.save(assessment)
            messages.success(request, "Question updated.")
            return redirect("assessment-manage", pk=opportunity.pk)
        return render(
            request,
            "assessments/question_form.html",
            {
                "form": form,
                "opportunity": opportunity,
                "assessment": assessment,
                "question": question,
            },
            status=400,
        )


class AssessmentQuestionDeleteView(EmployerRoleRequiredMixin, View):
    def post(self, request, pk, q_pk):
        opportunity = _employer_owned_opportunity(request, pk)
        assessment = get_object_or_404(Assessment, opportunity=opportunity)
        question = get_object_or_404(AssessmentQuestion, pk=q_pk, assessment=assessment)
        try:
            ensure_questions_editable(assessment)
            question.delete()
            messages.success(request, "Question removed.")
        except QuestionsFrozenError as exc:
            messages.error(request, str(exc))
        return redirect("assessment-manage", pk=opportunity.pk)


class AssessmentQuestionMoveView(EmployerRoleRequiredMixin, View):
    def post(self, request, pk, q_pk, direction):
        opportunity = _employer_owned_opportunity(request, pk)
        assessment = get_object_or_404(Assessment, opportunity=opportunity)
        try:
            ensure_questions_editable(assessment)
        except QuestionsFrozenError as exc:
            messages.error(request, str(exc))
            return redirect("assessment-manage", pk=opportunity.pk)
        question = get_object_or_404(AssessmentQuestion, pk=q_pk, assessment=assessment)
        ordered = list(assessment.questions.all())
        index = ordered.index(question)
        if direction == "up" and index > 0:
            neighbor = ordered[index - 1]
        elif direction == "down" and index < len(ordered) - 1:
            neighbor = ordered[index + 1]
        else:
            neighbor = None
        if neighbor is not None:
            question.order, neighbor.order = neighbor.order, question.order
            question.save(update_fields=["order", "updated_at"])
            neighbor.save(update_fields=["order", "updated_at"])
        return redirect("assessment-manage", pk=opportunity.pk)


class EmployerAssessmentResultView(EmployerRoleRequiredMixin, View):
    """GET /opportunities/<pk>/applicants/<app_pk>/assessment/ — the
    candidate's full attempt, question-by-question, with a grading form
    for any response still pending manual review."""

    def get(self, request, pk, app_pk):
        opportunity = _employer_owned_opportunity(request, pk)
        application = get_object_or_404(
            Application.objects.select_related("student"), pk=app_pk, opportunity=opportunity
        )
        attempt = (
            AssessmentAttempt.objects.filter(application=application)
            .select_related("assessment")
            .prefetch_related("responses__question")
            .first()
        )
        return render(
            request,
            "assessments/employer_result.html",
            {"opportunity": opportunity, "application": application, "attempt": attempt},
        )


class EmployerAssessmentReviewView(EmployerRoleRequiredMixin, View):
    def post(self, request, pk, app_pk, resp_pk):
        opportunity = _employer_owned_opportunity(request, pk)
        application = get_object_or_404(Application, pk=app_pk, opportunity=opportunity)
        response_obj = get_object_or_404(
            AssessmentResponse, pk=resp_pk, attempt__application=application
        )
        try:
            points_awarded = int(request.POST.get("points_awarded", ""))
        except ValueError:
            messages.error(request, "Points awarded must be a number.")
            return redirect("application-assessment-result", pk=pk, app_pk=app_pk)
        feedback = request.POST.get("feedback", "")
        try:
            review_response(response_obj, points_awarded, feedback, reviewer=request.user)
            messages.success(request, "Response reviewed.")
        except InvalidAssessmentStateError as exc:
            messages.error(request, str(exc))
        return redirect("application-assessment-result", pk=pk, app_pk=app_pk)


# --- Student: taking the assessment ---


def _student_owned_application(request, pk):
    return get_object_or_404(Application, opportunity_id=pk, student=request.user)


class StudentAssessmentView(StudentRoleRequiredMixin, View):
    """GET /opportunities/<pk>/assessment/ — the student's entry point:
    Start button if no attempt yet, a link into the take-form if
    in-progress, or the result/status if already submitted."""

    def get(self, request, pk):
        application = _student_owned_application(request, pk)
        assessment = get_object_or_404(
            Assessment, opportunity_id=pk, status=Assessment.Status.ACTIVE
        )
        attempt = AssessmentAttempt.objects.filter(
            assessment=assessment, application=application
        ).first()
        return render(
            request,
            "assessments/student_assessment.html",
            {"assessment": assessment, "application": application, "attempt": attempt},
        )


class StudentAssessmentStartView(StudentRoleRequiredMixin, View):
    def post(self, request, pk):
        application = _student_owned_application(request, pk)
        assessment = get_object_or_404(
            Assessment, opportunity_id=pk, status=Assessment.Status.ACTIVE
        )
        try:
            start_attempt(assessment, application, request.user)
        except NotEligibleForAssessmentError as exc:
            for reason in exc.reasons:
                messages.error(request, reason)
            return redirect("opportunity-detail", pk=pk)
        except AlreadySubmittedError as exc:
            messages.error(request, str(exc))
        return redirect("assessment-take", pk=pk)


class StudentAssessmentTakeView(StudentRoleRequiredMixin, View):
    def _get_attempt(self, request, pk):
        application = _student_owned_application(request, pk)
        assessment = get_object_or_404(Assessment, opportunity_id=pk)
        attempt = get_object_or_404(
            AssessmentAttempt, assessment=assessment, application=application
        )
        return assessment, attempt

    def get(self, request, pk):
        assessment, attempt = self._get_attempt(request, pk)
        if attempt.status != AssessmentAttempt.Status.IN_PROGRESS:
            return redirect("assessment-detail", pk=pk)
        return render(
            request,
            "assessments/take.html",
            {"assessment": assessment, "attempt": attempt, "questions": assessment.questions.all()},
        )

    def post(self, request, pk):
        assessment, attempt = self._get_attempt(request, pk)
        answers = []
        for question in assessment.questions.all():
            prefix = f"q_{question.pk}"
            if question.question_type in AssessmentQuestion.AUTO_GRADED_TYPES:
                selected_keys = request.POST.getlist(f"{prefix}_selected")
                answers.append({"question": question, "selected_keys": selected_keys})
            else:
                text_response = request.POST.get(f"{prefix}_text", "")
                link_url = request.POST.get(f"{prefix}_link", "")
                if text_response.strip() or link_url.strip():
                    answers.append(
                        {"question": question, "text_response": text_response, "link_url": link_url}
                    )

        try:
            submit_attempt(attempt, answers)
            messages.success(request, "Assessment submitted.")
        except InvalidAssessmentStateError as exc:
            messages.error(request, str(exc))
        except MissingRequiredAnswersError:
            messages.error(request, "Please answer every required question before submitting.")
            return render(
                request,
                "assessments/take.html",
                {
                    "assessment": assessment,
                    "attempt": attempt,
                    "questions": assessment.questions.all(),
                },
                status=400,
            )
        return redirect("assessment-detail", pk=pk)
