"""Shared query helpers for student-facing views. Reuses the existing
Application model from Phase 2.4 — no duplicate application data lives
here, only read-only aggregation over it.

The talent-discovery functions below (Phase 2.6) are a dedicated query
layer specifically so a future, more advanced search backend can replace
`filter_talent_queryset`/`filter_and_sort_talent` without the view layer
changing at all.
"""

from django.db.models import Count, Q

from applications.models import Application
from opportunities.models import parse_skill_names

from .models import StudentProfile

# Safety cap on how many discoverable profiles get materialized and
# evaluated in Python for the completeness filter/sort (see
# filter_and_sort_talent). At today's realistic data volumes this never
# binds; it exists so the query stays bounded if that stops being true —
# see ARCHITECTURE.md for the tradeoff this represents.
MAX_CANDIDATES_EVALUATED = 500


def get_or_create_profile(user):
    profile, _ = StudentProfile.objects.get_or_create(user=user)
    return profile


def student_dashboard_application_counts(user):
    """One grouped-count query, not one .count() per status — same pattern
    as employers/web_views.py::_employer_application_counts."""
    rows = Application.objects.filter(student=user).values("status").annotate(count=Count("id"))
    counts = {status: 0 for status, _ in Application.Status.choices}
    for row in rows:
        counts[row["status"]] = row["count"]
    counts["total"] = sum(counts.values())
    return counts


# --- Talent discovery (Phase 2.6) ---
#
# Three distinct authorization paths now exist over the same profile data,
# and this module only ever implements the third one:
#   1. Public profile page  — gated by StudentProfile.visibility alone.
#   2. Employer-via-application — gated by an existing Application, ignores
#      visibility entirely (see applications/web_views.py).
#   3. Employer talent discovery (here) — gated by employer role AND
#      visibility=PUBLIC AND is_discoverable=True AND the account being
#      active. Never merge these three checks into one.


def is_currently_discoverable(profile):
    """A cheap, in-memory mirror of `discoverable_profiles_queryset()`'s
    own filter conditions, for a single already-loaded instance — used
    by Phase 3.8's saved-search alerts to detect a false -> true
    discoverability transition without an extra query. Kept in this one
    function specifically so the two predicates can never silently drift
    apart; if `discoverable_profiles_queryset()`'s conditions ever
    change, this one must change with it."""
    return (
        profile.visibility == StudentProfile.Visibility.PUBLIC
        and profile.is_discoverable
        and profile.user.is_active
        and bool(profile.headline)
    )


def discoverable_profiles_queryset():
    """The base queryset for talent discovery — every other filter in this
    module starts from this, never from StudentProfile.objects.all(). A
    profile also needs a non-empty headline to appear: an entirely blank
    profile isn't "talent" to discover yet, just an account that exists."""
    return (
        StudentProfile.objects.filter(
            visibility=StudentProfile.Visibility.PUBLIC,
            is_discoverable=True,
            user__is_active=True,
        )
        .exclude(headline="")
        .select_related("user")
    )


def filter_talent_queryset(queryset, params):
    """Database-level filters only — search, skills, work mode,
    availability, education/location text. Only allow-listed choice values
    ever reach a .filter() call, and skill names are resolved through the
    same Skill table opportunities/applications already use — nothing here
    accepts a raw client value into an .order_by() or a field name."""
    query = (params.get("q") or "").strip()
    if query:
        queryset = queryset.filter(
            Q(headline__icontains=query)
            | Q(about__icontains=query)
            | Q(skills__skill__name__icontains=query)
            | Q(education__institution__icontains=query)
            | Q(education__field_of_study__icontains=query)
            | Q(education__program__icontains=query)
            | Q(projects__title__icontains=query)
            | Q(projects__description__icontains=query)
            | Q(projects__skills_used__name__icontains=query)
            | Q(experiences__job_title__icontains=query)
            | Q(experiences__organization__icontains=query)
            | Q(experiences__description__icontains=query)
            | Q(experiences__skills_used__name__icontains=query)
            | Q(certifications__name__icontains=query)
            | Q(certifications__issuing_organization__icontains=query)
        ).distinct()

    skill_names = parse_skill_names(params.get("skills") or "")
    skill_match = (params.get("skill_match") or "any").strip().lower()
    if skill_names:
        if skill_match == "all":
            # One .filter() call per required skill — each adds its own
            # join, which is what makes this AND-across-skills rather than
            # ANY-of-skills (a single field__in=[...] filter would only
            # ever express ANY, never ALL, for a multi-valued relation).
            for name in skill_names:
                queryset = queryset.filter(skills__skill__name__iexact=name)
        else:
            skill_match = "any"
            queryset = queryset.filter(skills__skill__name__in=skill_names)

    work_mode = params.get("work_mode") or ""
    if work_mode in StudentProfile.WorkModePreference.values:
        queryset = queryset.filter(work_mode_preference=work_mode)

    availability = params.get("availability") or ""
    if availability in StudentProfile.Availability.values:
        queryset = queryset.filter(availability=availability)

    education_field = (params.get("education_field") or "").strip()
    if education_field:
        queryset = queryset.filter(education__field_of_study__icontains=education_field)

    country = (params.get("country") or "").strip()
    if country:
        queryset = queryset.filter(country__icontains=country)

    city = (params.get("city") or "").strip()
    if city:
        queryset = queryset.filter(city__icontains=city)

    return queryset.distinct(), skill_match


def filter_and_sort_talent(params):
    """The one entry point the web view and the API view both call —
    returns (profiles, applied_skill_match, applied_sort) where `profiles`
    is a plain list (already paginate-able with Django's Paginator, which
    works on lists as well as querysets).

    Employment-interest and profile-completeness filtering happen here, in
    Python, over the *already* database-filtered and prefetched set —
    deliberately not reimplemented as a second SQL formula (see
    StudentProfile.profile_completeness and ARCHITECTURE.md for why).
    """
    queryset, skill_match = filter_talent_queryset(discoverable_profiles_queryset(), params)
    queryset = queryset.prefetch_related(
        "education",
        "skills__skill",
        "projects__skills_used",
        "experiences__skills_used",
        "certifications",
    ).order_by("-updated_at")[:MAX_CANDIDATES_EVALUATED]

    profiles = list(queryset)

    employment_interest = (params.get("employment_interest") or "").strip()
    if employment_interest:
        profiles = [p for p in profiles if employment_interest in p.employment_interest]

    min_completeness_raw = params.get("min_completeness")
    if min_completeness_raw:
        try:
            threshold = int(min_completeness_raw)
        except (TypeError, ValueError):
            threshold = None
        if threshold is not None:
            profiles = [p for p in profiles if p.profile_completeness() >= threshold]

    sort = params.get("sort") or "recent"
    if sort == "completeness":
        profiles.sort(key=lambda p: p.profile_completeness(), reverse=True)
    else:
        sort = "recent"
        profiles.sort(key=lambda p: p.updated_at, reverse=True)

    return profiles, skill_match, sort
