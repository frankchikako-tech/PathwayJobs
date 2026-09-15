from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from applications.models import Application
from core.permissions import IsEmployerRole, IsStudentRole
from opportunities.models import Opportunity
from verification.models import EvidenceVerification
from verification.queries import verification_badge
from verification.services import confirm_by_employer

from .models import ExperienceEvaluation, ExperienceParticipation, ExperienceTask, TaskSubmission
from .serializers import (
    EmployerEvaluationSerializer,
    EmployerTaskSerializer,
    ExperienceParticipationSerializer,
    StudentEvaluationSerializer,
)
from .services import (
    CapacityExceededError,
    DuplicateParticipationError,
    EmptySubmissionError,
    EvaluationLockedError,
    EvaluationNotEligibleError,
    InvalidParticipationStateError,
    InvalidSkillForEvaluationError,
    InvalidTransitionError,
    NotEligibleForAcceptanceError,
    TasksFrozenError,
    accept_applicant_into_experience,
    ensure_tasks_editable,
    get_or_create_draft_evaluation,
    mark_submission_reviewed,
    save_task_draft,
    submit_evaluation,
    submit_task,
    transition_participation_status,
)

# --- Employer ---


def _employer_owned_opportunity(request, pk):
    employer = getattr(request.user, "employer_profile", None)
    return get_object_or_404(Opportunity, pk=pk, employer=employer)


class AcceptApplicantAPIView(APIView):
    """POST /api/employers/me/opportunities/<pk>/applicants/<app_pk>/accept-experience/
    — the one place an application becomes a participation. Ownership is
    scoped through the opportunity, exactly like every other employer
    applicant-management endpoint."""

    permission_classes = [IsEmployerRole]

    def post(self, request, pk, app_pk):
        opportunity = _employer_owned_opportunity(request, pk)
        application = get_object_or_404(Application, pk=app_pk, opportunity=opportunity)
        try:
            participation = accept_applicant_into_experience(application, actor=request.user)
        except NotEligibleForAcceptanceError as exc:
            raise ValidationError({"detail": exc.reasons}) from exc
        except CapacityExceededError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except DuplicateParticipationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(
            ExperienceParticipationSerializer(participation).data, status=status.HTTP_201_CREATED
        )


class EmployerTaskListCreateAPIView(APIView):
    permission_classes = [IsEmployerRole]

    def get(self, request, pk):
        opportunity = _employer_owned_opportunity(request, pk)
        return Response(EmployerTaskSerializer(opportunity.experience_tasks.all(), many=True).data)

    def post(self, request, pk):
        opportunity = _employer_owned_opportunity(request, pk)
        try:
            ensure_tasks_editable(opportunity)
        except TasksFrozenError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        serializer = EmployerTaskSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        task = serializer.save(opportunity=opportunity, order=opportunity.experience_tasks.count())
        return Response(EmployerTaskSerializer(task).data, status=status.HTTP_201_CREATED)


class EmployerTaskDetailAPIView(APIView):
    permission_classes = [IsEmployerRole]

    def _get_task(self, request, pk, task_pk):
        opportunity = _employer_owned_opportunity(request, pk)
        return get_object_or_404(ExperienceTask, pk=task_pk, opportunity=opportunity)

    def get(self, request, pk, task_pk):
        return Response(EmployerTaskSerializer(self._get_task(request, pk, task_pk)).data)

    def patch(self, request, pk, task_pk):
        task = self._get_task(request, pk, task_pk)
        try:
            ensure_tasks_editable(task.opportunity)
        except TasksFrozenError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        serializer = EmployerTaskSerializer(task, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(EmployerTaskSerializer(task).data)

    def delete(self, request, pk, task_pk):
        task = self._get_task(request, pk, task_pk)
        try:
            ensure_tasks_editable(task.opportunity)
        except TasksFrozenError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        task.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class EmployerTaskMoveAPIView(APIView):
    permission_classes = [IsEmployerRole]

    def post(self, request, pk, task_pk):
        opportunity = _employer_owned_opportunity(request, pk)
        try:
            ensure_tasks_editable(opportunity)
        except TasksFrozenError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        task = get_object_or_404(ExperienceTask, pk=task_pk, opportunity=opportunity)
        direction = request.data.get("direction")
        ordered = list(opportunity.experience_tasks.all())
        index = ordered.index(task)
        if direction == "up" and index > 0:
            neighbor = ordered[index - 1]
        elif direction == "down" and index < len(ordered) - 1:
            neighbor = ordered[index + 1]
        else:
            return Response(
                {"detail": "Cannot move in that direction."}, status=status.HTTP_400_BAD_REQUEST
            )
        task.order, neighbor.order = neighbor.order, task.order
        task.save(update_fields=["order", "updated_at"])
        neighbor.save(update_fields=["order", "updated_at"])
        return Response(EmployerTaskSerializer(opportunity.experience_tasks.all(), many=True).data)


class EmployerParticipantListAPIView(APIView):
    permission_classes = [IsEmployerRole]

    def get(self, request, pk):
        opportunity = _employer_owned_opportunity(request, pk)
        participants = ExperienceParticipation.objects.filter(
            opportunity=opportunity
        ).select_related("student")
        return Response(ExperienceParticipationSerializer(participants, many=True).data)


def _employer_owned_participation(request, pk, participation_pk):
    opportunity = _employer_owned_opportunity(request, pk)
    return get_object_or_404(ExperienceParticipation, pk=participation_pk, opportunity=opportunity)


class EmployerParticipationDetailAPIView(APIView):
    permission_classes = [IsEmployerRole]

    def get(self, request, pk, participation_pk):
        participation = _employer_owned_participation(request, pk, participation_pk)
        return Response(ExperienceParticipationSerializer(participation).data)


class EmployerParticipationActionAPIView(APIView):
    """POST .../participants/<participation_pk>/action/<action>/ — start,
    complete, cancel. `withdraw` is deliberately not offered here — it's a
    separate, student-only action (see StudentParticipationWithdrawAPIView),
    same split as Application's withdraw/employer-actions."""

    permission_classes = [IsEmployerRole]

    ACTION_TARGET_STATUS = {
        "start": ExperienceParticipation.Status.IN_PROGRESS,
        "complete": ExperienceParticipation.Status.COMPLETED,
        "cancel": ExperienceParticipation.Status.CANCELLED,
    }

    def post(self, request, pk, participation_pk, action):
        participation = _employer_owned_participation(request, pk, participation_pk)
        target_status = self.ACTION_TARGET_STATUS.get(action)
        if target_status is None:
            return Response(
                {"detail": f"Unknown action '{action}'."}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            transition_participation_status(participation, target_status, actor=request.user)
        except InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(ExperienceParticipationSerializer(participation).data)


class ReviewSubmissionAPIView(APIView):
    permission_classes = [IsEmployerRole]

    def post(self, request, pk, participation_pk, submission_pk):
        participation = _employer_owned_participation(request, pk, participation_pk)
        submission = get_object_or_404(
            TaskSubmission, pk=submission_pk, participation=participation
        )
        mark_submission_reviewed(submission, reviewer=request.user)
        return Response(ExperienceParticipationSerializer(participation).data)


class EmployerVerifyParticipationAPIView(APIView):
    """POST .../participants/<participation_pk>/verify/ — the employer
    confirms this participation happened within their own recruitment
    relationship. Ownership comes entirely from
    `_employer_owned_participation`'s queryset, never from any ID in the
    request body (see verification/services.py::confirm_by_employer's
    docstring on source integrity)."""

    permission_classes = [IsEmployerRole]

    def post(self, request, pk, participation_pk):
        participation = _employer_owned_participation(request, pk, participation_pk)
        verification = confirm_by_employer(
            EvidenceVerification.SourceType.EXPERIENCE_PARTICIPATION,
            participation,
            actor=request.user,
            notes=request.data.get("notes", ""),
        )
        return Response(verification_badge(verification.level, verification.verified_at))


class EmployerVerifyTaskSubmissionAPIView(APIView):
    """POST .../participants/<participation_pk>/submissions/<submission_pk>/verify/
    — same shape as EmployerVerifyParticipationAPIView, for one submitted
    work sample instead of the whole participation."""

    permission_classes = [IsEmployerRole]

    def post(self, request, pk, participation_pk, submission_pk):
        participation = _employer_owned_participation(request, pk, participation_pk)
        submission = get_object_or_404(
            TaskSubmission, pk=submission_pk, participation=participation
        )
        verification = confirm_by_employer(
            EvidenceVerification.SourceType.TASK_SUBMISSION,
            submission,
            actor=request.user,
            notes=request.data.get("notes", ""),
        )
        return Response(verification_badge(verification.level, verification.verified_at))


class EmployerEvaluationAPIView(APIView):
    """GET/POST/PATCH .../experience/participants/<participation_pk>/evaluation/
    — same retrieve-or-create-or-update shape as AssessmentDetailAPIView
    (Phase 2.7), except POST is idempotent (returns the existing draft
    rather than erroring) since "start an evaluation" is a normal,
    repeatable entry point into "resume my draft," not a one-shot create."""

    permission_classes = [IsEmployerRole]

    def get(self, request, pk, participation_pk):
        participation = _employer_owned_participation(request, pk, participation_pk)
        evaluation = ExperienceEvaluation.objects.filter(participation=participation).first()
        if evaluation is None:
            return Response(
                {"detail": "No evaluation has been started for this participation yet."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(EmployerEvaluationSerializer(evaluation).data)

    def post(self, request, pk, participation_pk):
        participation = _employer_owned_participation(request, pk, participation_pk)
        try:
            evaluation = get_or_create_draft_evaluation(participation)
        except EvaluationNotEligibleError as exc:
            raise ValidationError({"detail": exc.reasons}) from exc
        return Response(
            EmployerEvaluationSerializer(evaluation).data, status=status.HTTP_201_CREATED
        )

    def patch(self, request, pk, participation_pk):
        participation = _employer_owned_participation(request, pk, participation_pk)
        evaluation = get_object_or_404(ExperienceEvaluation, participation=participation)

        serializer = EmployerEvaluationSerializer(evaluation, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        try:
            serializer.save()
        except EvaluationLockedError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except InvalidSkillForEvaluationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(EmployerEvaluationSerializer(evaluation).data)


class EmployerEvaluationSubmitAPIView(APIView):
    permission_classes = [IsEmployerRole]

    def post(self, request, pk, participation_pk):
        participation = _employer_owned_participation(request, pk, participation_pk)
        evaluation = get_object_or_404(ExperienceEvaluation, participation=participation)
        try:
            submit_evaluation(evaluation, actor=request.user)
        except EvaluationLockedError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except EvaluationNotEligibleError as exc:
            raise ValidationError({"detail": exc.reasons}) from exc
        return Response(EmployerEvaluationSerializer(evaluation).data)


# --- Student ---


class MyExperienceListAPIView(APIView):
    permission_classes = [IsStudentRole]

    def get(self, request):
        participations = ExperienceParticipation.objects.filter(
            student=request.user
        ).select_related("opportunity")
        return Response(ExperienceParticipationSerializer(participations, many=True).data)


def _own_participation(request, participation_pk):
    return get_object_or_404(ExperienceParticipation, pk=participation_pk, student=request.user)


class MyExperienceDetailAPIView(APIView):
    permission_classes = [IsStudentRole]

    def get(self, request, participation_pk):
        participation = _own_participation(request, participation_pk)
        return Response(ExperienceParticipationSerializer(participation).data)


class MyExperienceWithdrawAPIView(APIView):
    permission_classes = [IsStudentRole]

    def post(self, request, participation_pk):
        participation = _own_participation(request, participation_pk)
        try:
            transition_participation_status(
                participation, ExperienceParticipation.Status.WITHDRAWN, actor=request.user
            )
        except InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(ExperienceParticipationSerializer(participation).data)


class TaskDraftAPIView(APIView):
    permission_classes = [IsStudentRole]

    def post(self, request, participation_pk, task_pk):
        participation = _own_participation(request, participation_pk)
        task = get_object_or_404(ExperienceTask, pk=task_pk, opportunity=participation.opportunity)
        try:
            submission = save_task_draft(
                participation,
                task,
                request.data.get("text_response", ""),
                request.data.get("link_url", ""),
            )
        except InvalidParticipationStateError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(
            {
                "id": submission.pk,
                "task": submission.task_id,
                "text_response": submission.text_response,
                "link_url": submission.link_url,
                "is_submitted": submission.is_submitted,
            }
        )


class TaskSubmitAPIView(APIView):
    permission_classes = [IsStudentRole]

    def post(self, request, participation_pk, task_pk):
        participation = _own_participation(request, participation_pk)
        task = get_object_or_404(ExperienceTask, pk=task_pk, opportunity=participation.opportunity)
        try:
            submit_task(
                participation,
                task,
                request.data.get("text_response", ""),
                request.data.get("link_url", ""),
                actor=request.user,
            )
        except InvalidParticipationStateError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except EmptySubmissionError as exc:
            raise ValidationError({"detail": [str(exc)]}) from exc
        return Response(ExperienceParticipationSerializer(participation).data)


class MyEvaluationAPIView(APIView):
    """GET /api/experiences/<participation_pk>/evaluation/ — the caller's
    own participation only (ownership is `_own_participation`'s queryset,
    same as every other student-facing endpoint here), and only ever a
    `submitted` evaluation — a `draft` is never fetchable by the student
    at all, regardless of how far along the employer got. This is a
    queryset filter, not a status check after fetching, so an in-progress
    draft's existence is never confirmed to the student either."""

    permission_classes = [IsStudentRole]

    def get(self, request, participation_pk):
        participation = _own_participation(request, participation_pk)
        evaluation = ExperienceEvaluation.objects.filter(
            participation=participation, status=ExperienceEvaluation.Status.SUBMITTED
        ).first()
        if evaluation is None:
            return Response(
                {"detail": "No evaluation is available for this experience yet."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(StudentEvaluationSerializer(evaluation).data)
