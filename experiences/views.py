from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from applications.models import Application
from core.permissions import IsEmployerRole, IsStudentRole
from opportunities.models import Opportunity

from .models import ExperienceEvaluation, ExperienceParticipation, ExperienceTask, TaskSubmission
from .serializers import (
    EmployerEvaluationSerializer,
    EmployerTaskSerializer,
    EvaluationSkillInputSerializer,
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
    set_skill_ratings,
    submit_evaluation,
    submit_task,
    transition_participation_status,
    update_evaluation_draft,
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


def _resolve_skill_ratings(raw_items):
    """Validates each item's shape via EvaluationSkillInputSerializer and
    resolves `skill` from an ID to a Skill instance — `set_skill_ratings`
    itself then checks that instance against the opportunity's own tagged
    skills, so an ID for a real-but-unrelated Skill row is still rejected,
    not just an invalid ID."""
    from opportunities.models import Skill

    input_serializer = EvaluationSkillInputSerializer(data=raw_items, many=True)
    input_serializer.is_valid(raise_exception=True)
    resolved = []
    for item in input_serializer.validated_data:
        skill = get_object_or_404(Skill, pk=item["skill"])
        resolved.append({"skill": skill, "rating": item["rating"], "comment": item.get("comment", "")})
    return resolved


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

        data = dict(request.data)
        skill_ratings_raw = data.pop("skill_ratings", None)

        serializer = EmployerEvaluationSerializer(evaluation, data=data, partial=True)
        serializer.is_valid(raise_exception=True)
        try:
            update_evaluation_draft(evaluation, serializer.validated_data)
            if skill_ratings_raw is not None:
                set_skill_ratings(evaluation, _resolve_skill_ratings(skill_ratings_raw))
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
