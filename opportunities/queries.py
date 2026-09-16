"""Shared query-building for opportunity discovery, used by both the web
view (opportunities/web_views.py) and the API view (opportunities/views.py)
so search/filter/sort behavior can't drift between the two front doors.
"""

from django.db.models import F, Q

from employers.models import Employer

from .models import Opportunity


def published_queryset():
    """The single source of public discovery — web and API, list and
    detail, all route through this. Staff-disabled opportunities are
    excluded here (not just hidden in a template) so there is no forgotten
    API or web path that can still surface one."""
    return Opportunity.objects.filter(
        status=Opportunity.Status.PUBLISHED, is_disabled_by_staff=False
    ).select_related("employer")


def filter_opportunities(queryset, params):
    """`params` is anything dict-like with .get (QueryDict or a plain dict).
    Only allow-listed choice values ever reach a .filter() call — arbitrary
    client-supplied strings for type/work_mode are silently ignored rather
    than passed through, so there's no arbitrary-field-injection surface."""
    query = (params.get("q") or "").strip()
    if query:
        queryset = queryset.filter(
            Q(title__icontains=query)
            | Q(description__icontains=query)
            | Q(employer__name__icontains=query)
            | Q(required_skills__name__icontains=query)
            | Q(preferred_skills__name__icontains=query)
        ).distinct()

    opportunity_type = params.get("type") or ""
    if opportunity_type in Opportunity.OpportunityType.values:
        queryset = queryset.filter(opportunity_type=opportunity_type)

    work_mode = params.get("work_mode") or ""
    if work_mode in Employer.WorkMode.values:
        queryset = queryset.filter(work_mode=work_mode)

    location = params.get("location") or ""
    if location:
        queryset = queryset.filter(location=location)

    return queryset


def order_opportunities(queryset, sort):
    """Returns (queryset, normalized_sort). `sort` is never passed straight
    to .order_by() — only these two explicit, allow-listed orderings exist,
    so a client can't request ordering by an arbitrary column."""
    if sort == "deadline":
        return queryset.order_by(F("application_deadline").asc(nulls_last=True)), "deadline"
    return queryset.order_by("-published_at"), "recent"
