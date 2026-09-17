"""Server-rendered moderation UI — small, contextual "Report" forms
integrated into existing pages (never a standalone "report anyone"
page), a reporter-facing report-history page, and the staff review
queue. Staff-only via StaffRoleRequiredMixin, the same
`RoleRequiredMixin` base every other role-gated view in this project
uses."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from accounts.models import User
from applications.models import Application
from core.mixins import RoleRequiredMixin
from employers.web_views import EmployerRoleRequiredMixin
from experiences.models import ExperienceParticipation
from messaging.models import Conversation, Message
from opportunities.models import Opportunity
from opportunities.queries import published_queryset

from . import queries, services
from .models import ModerationReport

QUEUE_PAGE_SIZE = 25
MY_REPORTS_PAGE_SIZE = 20


class StaffRoleRequiredMixin(RoleRequiredMixin):
    required_role = User.Role.ADMIN


class StudentRoleRequiredMixin(RoleRequiredMixin):
    required_role = User.Role.STUDENT


def _employer_of(request):
    return getattr(request.user, "employer_profile", None)


def _render_report_form(request, *, target_label, post_url, back_url):
    return render(
        request,
        "moderation/report_form.html",
        {
            "target_label": target_label,
            "post_url": post_url,
            "back_url": back_url,
            "reasons": ModerationReport.Reason.choices,
        },
    )


def _submit_report(request, create_fn, target, redirect_url):
    reason = request.POST.get("reason", "")
    description = request.POST.get("description", "")
    try:
        create_fn(request.user, target, reason, description)
        messages.success(request, "Your report has been submitted for review.")
    except services.SelfReportError as exc:
        messages.error(request, str(exc))
    except services.TargetNotAccessibleError:
        raise Http404 from None
    except (services.DuplicateReportError, services.ReportValidationError) as exc:
        messages.error(request, str(exc))
    return redirect(redirect_url)


# --- Reporting: opportunity ---


class ReportOpportunityView(LoginRequiredMixin, View):
    def get(self, request, pk):
        opportunity = get_object_or_404(published_queryset(), pk=pk)
        return _render_report_form(
            request,
            target_label=f"Opportunity: {opportunity.title}",
            post_url=reverse("report-opportunity", args=[pk]),
            back_url=reverse("opportunity-detail", args=[pk]),
        )

    def post(self, request, pk):
        opportunity = get_object_or_404(published_queryset(), pk=pk)
        return _submit_report(
            request,
            services.create_opportunity_report,
            opportunity,
            reverse("opportunity-detail", args=[pk]),
        )


# --- Reporting: user (student's own public profile page) ---


class ReportUserView(LoginRequiredMixin, View):
    def get(self, request, username):
        target = get_object_or_404(User, username=username)
        return _render_report_form(
            request,
            target_label=f"User: {target.username}",
            post_url=reverse("report-user", args=[username]),
            back_url=reverse("student-public-profile", args=[username]),
        )

    def post(self, request, username):
        target = get_object_or_404(User, username=username)
        return _submit_report(
            request,
            services.create_user_report,
            target,
            reverse("student-public-profile", args=[username]),
        )


# --- Reporting: application ---


class ReportApplicationView(StudentRoleRequiredMixin, View):
    def get(self, request, pk):
        application = get_object_or_404(Application, pk=pk, student=request.user)
        return _render_report_form(
            request,
            target_label=f"Application: {application.opportunity.title}",
            post_url=reverse("report-application", args=[pk]),
            back_url=reverse("application-detail", args=[pk]),
        )

    def post(self, request, pk):
        application = get_object_or_404(Application, pk=pk, student=request.user)
        return _submit_report(
            request,
            services.create_application_report,
            application,
            reverse("application-detail", args=[pk]),
        )


class EmployerReportApplicationView(EmployerRoleRequiredMixin, View):
    def get(self, request, pk, app_pk):
        employer = _employer_of(request)
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)
        application = get_object_or_404(Application, pk=app_pk, opportunity=opportunity)
        return _render_report_form(
            request,
            target_label=f"Application: {application.student.username}",
            post_url=reverse("report-application-employer", args=[pk, app_pk]),
            back_url=reverse("application-candidate-detail", args=[pk, app_pk]),
        )

    def post(self, request, pk, app_pk):
        employer = _employer_of(request)
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)
        application = get_object_or_404(Application, pk=app_pk, opportunity=opportunity)
        return _submit_report(
            request,
            services.create_application_report,
            application,
            reverse("application-candidate-detail", args=[pk, app_pk]),
        )


# --- Reporting: experience participation ---


class ReportExperienceView(StudentRoleRequiredMixin, View):
    def get(self, request, participation_pk):
        participation = get_object_or_404(
            ExperienceParticipation, pk=participation_pk, student=request.user
        )
        return _render_report_form(
            request,
            target_label=f"Experience: {participation.opportunity.title}",
            post_url=reverse("report-experience", args=[participation_pk]),
            back_url=reverse("my-experience-detail", args=[participation_pk]),
        )

    def post(self, request, participation_pk):
        participation = get_object_or_404(
            ExperienceParticipation, pk=participation_pk, student=request.user
        )
        return _submit_report(
            request,
            services.create_experience_report,
            participation,
            reverse("my-experience-detail", args=[participation_pk]),
        )


class EmployerReportExperienceView(EmployerRoleRequiredMixin, View):
    def get(self, request, pk, participation_pk):
        employer = _employer_of(request)
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)
        participation = get_object_or_404(
            ExperienceParticipation, pk=participation_pk, opportunity=opportunity
        )
        return _render_report_form(
            request,
            target_label=f"Experience: {participation.student.username}",
            post_url=reverse("report-experience-employer", args=[pk, participation_pk]),
            back_url=reverse("experience-participation-detail", args=[pk, participation_pk]),
        )

    def post(self, request, pk, participation_pk):
        employer = _employer_of(request)
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)
        participation = get_object_or_404(
            ExperienceParticipation, pk=participation_pk, opportunity=opportunity
        )
        return _submit_report(
            request,
            services.create_experience_report,
            participation,
            reverse("experience-participation-detail", args=[pk, participation_pk]),
        )


# --- Reporting: message / conversation ---


class ReportMessageView(LoginRequiredMixin, View):
    def get(self, request, message_pk):
        message = get_object_or_404(Message.objects.select_related("conversation"), pk=message_pk)
        if not queries.message_visible_to(message, request.user):
            raise Http404
        return _render_report_form(
            request,
            target_label="A message in this conversation",
            post_url=reverse("report-message", args=[message_pk]),
            back_url=reverse("conversation-detail", args=[message.conversation_id]),
        )

    def post(self, request, message_pk):
        message = get_object_or_404(Message.objects.select_related("conversation"), pk=message_pk)
        return _submit_report(
            request,
            services.create_message_report,
            message,
            reverse("conversation-detail", args=[message.conversation_id]),
        )


class ReportConversationView(LoginRequiredMixin, View):
    def get(self, request, pk):
        conversation = get_object_or_404(Conversation, pk=pk)
        if not queries.conversation_visible_to(conversation, request.user):
            raise Http404
        return _render_report_form(
            request,
            target_label="This conversation",
            post_url=reverse("report-conversation", args=[pk]),
            back_url=reverse("conversation-detail", args=[pk]),
        )

    def post(self, request, pk):
        conversation = get_object_or_404(Conversation, pk=pk)
        return _submit_report(
            request,
            services.create_conversation_report,
            conversation,
            reverse("conversation-detail", args=[pk]),
        )


# --- Reporter's own report history ---


class MyReportListView(LoginRequiredMixin, View):
    def get(self, request):
        queryset = queries.reports_for_reporter(request.user)
        page_obj = Paginator(queryset, MY_REPORTS_PAGE_SIZE).get_page(request.GET.get("page"))
        return render(request, "moderation/my_reports.html", {"page_obj": page_obj})


class MyReportDetailView(LoginRequiredMixin, View):
    """The reporter's own view of one report — status and dates only,
    never staff-only fields, never the live target (Section 17)."""

    def get(self, request, pk):
        report = get_object_or_404(queries.reports_for_reporter(request.user), pk=pk)
        return render(request, "moderation/my_report_detail.html", {"report": report})


# --- Staff ---


class StaffModerationQueueView(StaffRoleRequiredMixin, View):
    def get(self, request):
        queryset = queries.report_queue(
            status=request.GET.get("status", ""),
            target_type=request.GET.get("target_type", ""),
            reason=request.GET.get("reason", ""),
            assigned_to_id=request.GET.get("assigned_to") or None,
            search=request.GET.get("q", ""),
        )
        page_obj = Paginator(queryset, QUEUE_PAGE_SIZE).get_page(request.GET.get("page"))
        context = {
            "page_obj": page_obj,
            "status": request.GET.get("status", ""),
            "target_type": request.GET.get("target_type", ""),
            "reason": request.GET.get("reason", ""),
            "q": request.GET.get("q", ""),
            "statuses": ModerationReport.Status.choices,
            "target_types": ModerationReport.TargetType.choices,
            "reasons": ModerationReport.Reason.choices,
        }
        return render(request, "moderation/staff_queue.html", context)


class StaffModerationReportDetailView(StaffRoleRequiredMixin, View):
    def get(self, request, pk):
        report = get_object_or_404(queries.report_detail_queryset(), pk=pk)
        services.log_private_content_access(report, request.user)
        message_context = None
        if report.target_type == ModerationReport.TargetType.MESSAGE:
            message_context = queries.bounded_message_context(report.message)
        elif report.target_type == ModerationReport.TargetType.CONVERSATION:
            message_context = queries.bounded_conversation_context(report.conversation)
        return render(
            request,
            "moderation/staff_report_detail.html",
            {
                "report": report,
                "message_context": message_context,
                "reported_message_id": report.message_id,
            },
        )


class StaffModerationReportActionView(StaffRoleRequiredMixin, View):
    def post(self, request, pk, action):
        report = get_object_or_404(ModerationReport, pk=pk)
        reason = request.POST.get("reason", "")
        note = request.POST.get("note", "")
        try:
            if action == "claim":
                services.claim_report(report, request.user)
                messages.success(request, "Report claimed.")
            elif action == "start-review":
                services.start_review(report, request.user)
                messages.success(request, "Review started.")
            elif action == "resolve":
                services.resolve_report(report, request.user, reason)
                messages.success(request, "Report resolved.")
            elif action == "dismiss":
                services.dismiss_report(report, request.user, reason)
                messages.success(request, "Report dismissed.")
            elif action == "escalate":
                services.escalate_report(report, request.user, reason)
                messages.success(request, "Report escalated.")
            elif action == "note":
                services.add_internal_note(report, request.user, note)
                messages.success(request, "Note added.")
            elif action == "suspend_user":
                services.suspend_reported_user(report, request.user, reason)
                messages.success(request, "Account suspended.")
            elif action == "disable_opportunity":
                services.disable_reported_opportunity(report, request.user, reason)
                messages.success(request, "Opportunity disabled.")
            else:
                messages.error(request, f"Unknown action '{action}'.")
        except (services.ModerationError, ValueError) as exc:
            messages.error(request, str(exc))
        return redirect("staff-moderation-report-detail", pk=pk)
