from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from applications.models import Application
from core.permissions import IsEmployerRole, IsStudentRole
from opportunities.models import Opportunity

from .models import Assessment, AssessmentAttempt, AssessmentQuestion, AssessmentResponse
from .serializers import (
    AssessmentAttemptSerializer,
    AssessmentSerializer,
    EmployerQuestionSerializer,
    ReviewResponseSerializer,
    StudentAssessmentSerializer,
    StudentQuestionSerializer,
)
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

# --- Employer: assessment management ---


def _employer_owned_opportunity(request, pk):
    employer = getattr(request.user, "employer_profile", None)
    return get_object_or_404(Opportunity, pk=pk, employer=employer)


def _employer_owned_assessment(request, pk):
    opportunity = _employer_owned_opportunity(request, pk)
    return get_object_or_404(Assessment, opportunity=opportunity)


class AssessmentDetailAPIView(APIView):
    """GET/POST/PATCH /api/employers/me/opportunities/<pk>/assessment/ —
    one endpoint covering retrieve-or-create-or-update, since an
    opportunity has at most one assessment. `opportunity` is never
    accepted from the client — always derived from the URL + ownership
    check, same pattern as MyOpportunityListCreateAPIView."""

    permission_classes = [IsEmployerRole]

    def get(self, request, pk):
        assessment = _employer_owned_assessment(request, pk)
        return Response(AssessmentSerializer(assessment).data)

    def post(self, request, pk):
        opportunity = _employer_owned_opportunity(request, pk)
        if Assessment.objects.filter(opportunity=opportunity).exists():
            raise ValidationError("This opportunity already has an assessment.")
        serializer = AssessmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        assessment = serializer.save(opportunity=opportunity)
        return Response(AssessmentSerializer(assessment).data, status=status.HTTP_201_CREATED)

    def patch(self, request, pk):
        assessment = _employer_owned_assessment(request, pk)
        serializer = AssessmentSerializer(assessment, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(AssessmentSerializer(assessment).data)


class AssessmentActionAPIView(APIView):
    """POST /api/employers/me/opportunities/<pk>/assessment/action/<action>/
    — activate, deactivate. Mirrors OpportunityActionAPIView exactly."""

    permission_classes = [IsEmployerRole]

    ACTION_TARGET_STATUS = {
        "activate": Assessment.Status.ACTIVE,
        "deactivate": Assessment.Status.INACTIVE,
    }

    def post(self, request, pk, action):
        assessment = _employer_owned_assessment(request, pk)
        target_status = self.ACTION_TARGET_STATUS.get(action)
        if target_status is None:
            return Response(
                {"detail": f"Unknown action '{action}'."}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            transition_assessment_status(assessment, target_status, actor=request.user)
        except NotActivatableError as exc:
            return Response(
                {
                    "detail": "Cannot activate yet.",
                    "missing_requirements": exc.missing_requirements,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        except InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(AssessmentSerializer(assessment).data)


class AssessmentQuestionListCreateAPIView(APIView):
    permission_classes = [IsEmployerRole]

    def get(self, request, pk):
        assessment = _employer_owned_assessment(request, pk)
        return Response(EmployerQuestionSerializer(assessment.questions.all(), many=True).data)

    def post(self, request, pk):
        assessment = _employer_owned_assessment(request, pk)
        try:
            ensure_questions_editable(assessment)
        except QuestionsFrozenError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        serializer = EmployerQuestionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        question = serializer.save(assessment=assessment, order=assessment.questions.count())
        return Response(EmployerQuestionSerializer(question).data, status=status.HTTP_201_CREATED)


class AssessmentQuestionDetailAPIView(APIView):
    permission_classes = [IsEmployerRole]

    def _get_question(self, request, pk, q_pk):
        assessment = _employer_owned_assessment(request, pk)
        return get_object_or_404(AssessmentQuestion, pk=q_pk, assessment=assessment)

    def get(self, request, pk, q_pk):
        question = self._get_question(request, pk, q_pk)
        return Response(EmployerQuestionSerializer(question).data)

    def patch(self, request, pk, q_pk):
        question = self._get_question(request, pk, q_pk)
        try:
            ensure_questions_editable(question.assessment)
        except QuestionsFrozenError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        serializer = EmployerQuestionSerializer(question, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(EmployerQuestionSerializer(question).data)

    def delete(self, request, pk, q_pk):
        question = self._get_question(request, pk, q_pk)
        try:
            ensure_questions_editable(question.assessment)
        except QuestionsFrozenError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        question.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class AssessmentQuestionMoveAPIView(APIView):
    """POST .../questions/<q_pk>/move/ — body {"direction": "up"|"down"}.
    Swaps `order` with the adjacent question rather than a full reorder-
    all-at-once operation — the simplest implementation that still lets
    an employer fix question ordering."""

    permission_classes = [IsEmployerRole]

    def post(self, request, pk, q_pk):
        assessment = _employer_owned_assessment(request, pk)
        try:
            ensure_questions_editable(assessment)
        except QuestionsFrozenError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        question = get_object_or_404(AssessmentQuestion, pk=q_pk, assessment=assessment)
        direction = request.data.get("direction")
        ordered = list(assessment.questions.all())
        index = ordered.index(question)
        if direction == "up" and index > 0:
            neighbor = ordered[index - 1]
        elif direction == "down" and index < len(ordered) - 1:
            neighbor = ordered[index + 1]
        else:
            return Response(
                {"detail": "Cannot move in that direction."}, status=status.HTTP_400_BAD_REQUEST
            )
        question.order, neighbor.order = neighbor.order, question.order
        question.save(update_fields=["order", "updated_at"])
        neighbor.save(update_fields=["order", "updated_at"])
        return Response(EmployerQuestionSerializer(assessment.questions.all(), many=True).data)


class EmployerAssessmentResultAPIView(APIView):
    """GET /api/employers/me/opportunities/<pk>/applicants/<app_pk>/assessment/
    — scoped through both the caller's own opportunity AND that specific
    application, so another employer's opportunity (or another
    application) 404s here, never leaking whether an attempt exists."""

    permission_classes = [IsEmployerRole]

    def get(self, request, pk, app_pk):
        opportunity = _employer_owned_opportunity(request, pk)
        application = get_object_or_404(Application, pk=app_pk, opportunity=opportunity)
        attempt = AssessmentAttempt.objects.filter(application=application).first()
        if attempt is None:
            return Response(
                {"detail": "This candidate has not started the assessment."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(AssessmentAttemptSerializer(attempt).data)


class ReviewResponseAPIView(APIView):
    permission_classes = [IsEmployerRole]

    def post(self, request, pk, app_pk, resp_pk):
        opportunity = _employer_owned_opportunity(request, pk)
        application = get_object_or_404(Application, pk=app_pk, opportunity=opportunity)
        response_obj = get_object_or_404(
            AssessmentResponse, pk=resp_pk, attempt__application=application
        )
        serializer = ReviewResponseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            review_response(
                response_obj,
                serializer.validated_data["points_awarded"],
                serializer.validated_data.get("feedback", ""),
                reviewer=request.user,
            )
        except InvalidAssessmentStateError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(AssessmentAttemptSerializer(response_obj.attempt).data)


# --- Student: taking the assessment ---


def _student_owned_application(request, pk):
    return get_object_or_404(Application, opportunity_id=pk, student=request.user)


class OpportunityAssessmentAPIView(APIView):
    """GET /api/opportunities/<pk>/assessment/ — requires the caller to
    already have an application to this opportunity (the same "has a
    recruitment relationship" gate applications/serializers.py uses for
    candidate_profile). Includes the question list, WITHOUT correct
    answers, only while there's an in-progress attempt to answer — before
    starting, or after submitting, only metadata is returned."""

    permission_classes = [IsStudentRole]

    def get(self, request, pk):
        application = _student_owned_application(request, pk)
        assessment = get_object_or_404(
            Assessment, opportunity_id=pk, status=Assessment.Status.ACTIVE
        )
        attempt = AssessmentAttempt.objects.filter(
            assessment=assessment, application=application
        ).first()

        data = StudentAssessmentSerializer(assessment).data
        if attempt is not None and attempt.status == AssessmentAttempt.Status.IN_PROGRESS:
            data["questions"] = StudentQuestionSerializer(
                assessment.questions.all(), many=True
            ).data
        else:
            data["questions"] = []
        data["attempt"] = AssessmentAttemptSerializer(attempt).data if attempt else None
        return Response(data)


class StartAssessmentAPIView(APIView):
    permission_classes = [IsStudentRole]

    def post(self, request, pk):
        application = _student_owned_application(request, pk)
        assessment = get_object_or_404(
            Assessment, opportunity_id=pk, status=Assessment.Status.ACTIVE
        )
        try:
            attempt = start_attempt(assessment, application, request.user)
        except NotEligibleForAssessmentError as exc:
            raise ValidationError({"detail": exc.reasons}) from exc
        except AlreadySubmittedError as exc:
            raise ValidationError({"detail": [str(exc)]}) from exc
        return Response(AssessmentAttemptSerializer(attempt).data)


class SubmitAssessmentAPIView(APIView):
    """POST /api/opportunities/<pk>/assessment/submit/ — body:
    {"responses": [{"question": id, "selected_keys": [...]}, {"question":
    id, "text_response": "...", "link_url": "..."}, ...]}. A single
    atomic submission rather than a separate per-question save endpoint —
    a deliberate simplification given there is no time limit forcing
    incremental saves; see ARCHITECTURE.md."""

    permission_classes = [IsStudentRole]

    def post(self, request, pk):
        application = _student_owned_application(request, pk)
        assessment = get_object_or_404(Assessment, opportunity_id=pk)
        attempt = AssessmentAttempt.objects.filter(
            assessment=assessment, application=application
        ).first()
        if attempt is None:
            raise ValidationError({"detail": ["Start the assessment before submitting."]})

        raw_responses = request.data.get("responses", [])
        if not isinstance(raw_responses, list):
            raise ValidationError({"responses": "Must be a list."})

        questions_by_id = {q.pk: q for q in assessment.questions.all()}
        answers = []
        for item in raw_responses:
            question_id = item.get("question")
            question = questions_by_id.get(question_id)
            if question is None:
                continue
            answers.append(
                {
                    "question": question,
                    "selected_keys": item.get("selected_keys") or [],
                    "text_response": item.get("text_response") or "",
                    "link_url": item.get("link_url") or "",
                }
            )

        try:
            attempt = submit_attempt(attempt, answers)
        except InvalidAssessmentStateError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except MissingRequiredAnswersError as exc:
            raise ValidationError(
                {"detail": "Answer every required question.", "question_ids": exc.question_ids}
            ) from exc
        return Response(AssessmentAttemptSerializer(attempt).data)
