"""Service layer for saved searches and the alerts they trigger.
Deliberately thin around matching: every actual filtering decision is
delegated to the exact same canonical query helpers talent discovery
and opportunity discovery already use
(`students.queries.filter_talent_queryset`,
`opportunities.queries.filter_opportunities`) — this module only adds
"evaluate this one record" and "who should be alerted" on top of them.
See criteria.py for the validated criteria schema and models.py for why
editing a search bumps `criteria_version` instead of needing a second
match-tracking table.
"""

from core.models import AuditLog
from employers.models import Employer
from notifications.services import notify_opportunity_search_match, notify_talent_search_match
from opportunities.queries import filter_opportunities, published_queryset
from students.queries import (
    discoverable_profiles_queryset,
    filter_talent_queryset,
    is_currently_discoverable,
)

from .criteria import (
    MAX_SEARCHES_PER_OWNER,
    OpportunitySearchCriteriaSerializer,
    TalentSearchCriteriaSerializer,
    clean_criteria,
)
from .models import EmployerTalentSearch, StudentOpportunitySearch


class TooManySavedSearchesError(Exception):
    pass


# --- CRUD ---


def create_talent_search(employer, name, raw_criteria):
    if EmployerTalentSearch.objects.filter(employer=employer).count() >= MAX_SEARCHES_PER_OWNER:
        raise TooManySavedSearchesError(
            f"You can save at most {MAX_SEARCHES_PER_OWNER} talent searches."
        )
    criteria = clean_criteria(TalentSearchCriteriaSerializer, raw_criteria)
    search = EmployerTalentSearch.objects.create(employer=employer, name=name, criteria=criteria)
    AuditLog.objects.create(
        actor=employer.owner,
        action="talent_search.created",
        target_type="EmployerTalentSearch",
        target_id=str(search.pk),
        metadata={"employer_id": employer.pk},
    )
    return search


def update_talent_search(search, name=None, raw_criteria=None):
    """Editing criteria bumps `criteria_version` — see models.py's
    docstring for why this is the whole of this milestone's "treat an
    edited search as new for alerting" mechanism. Renaming alone (no
    criteria change) does not bump it."""
    update_fields = ["updated_at"]
    if name is not None:
        search.name = name
        update_fields.append("name")
    if raw_criteria is not None:
        search.criteria = clean_criteria(TalentSearchCriteriaSerializer, raw_criteria)
        search.criteria_version += 1
        update_fields += ["criteria", "criteria_version"]
    search.save(update_fields=update_fields)
    AuditLog.objects.create(
        actor=search.employer.owner,
        action="talent_search.edited",
        target_type="EmployerTalentSearch",
        target_id=str(search.pk),
        metadata={"criteria_version": search.criteria_version},
    )
    return search


def delete_talent_search(search):
    AuditLog.objects.create(
        actor=search.employer.owner,
        action="talent_search.deleted",
        target_type="EmployerTalentSearch",
        target_id=str(search.pk),
        metadata={},
    )
    search.delete()


def create_opportunity_search(student, name, raw_criteria):
    if StudentOpportunitySearch.objects.filter(student=student).count() >= MAX_SEARCHES_PER_OWNER:
        raise TooManySavedSearchesError(
            f"You can save at most {MAX_SEARCHES_PER_OWNER} opportunity searches."
        )
    criteria = clean_criteria(OpportunitySearchCriteriaSerializer, raw_criteria)
    search = StudentOpportunitySearch.objects.create(student=student, name=name, criteria=criteria)
    AuditLog.objects.create(
        actor=student,
        action="opportunity_search.created",
        target_type="StudentOpportunitySearch",
        target_id=str(search.pk),
        metadata={},
    )
    return search


def update_opportunity_search(search, name=None, raw_criteria=None):
    update_fields = ["updated_at"]
    if name is not None:
        search.name = name
        update_fields.append("name")
    if raw_criteria is not None:
        search.criteria = clean_criteria(OpportunitySearchCriteriaSerializer, raw_criteria)
        search.criteria_version += 1
        update_fields += ["criteria", "criteria_version"]
    search.save(update_fields=update_fields)
    AuditLog.objects.create(
        actor=search.student,
        action="opportunity_search.edited",
        target_type="StudentOpportunitySearch",
        target_id=str(search.pk),
        metadata={"criteria_version": search.criteria_version},
    )
    return search


def delete_opportunity_search(search):
    AuditLog.objects.create(
        actor=search.student,
        action="opportunity_search.deleted",
        target_type="StudentOpportunitySearch",
        target_id=str(search.pk),
        metadata={},
    )
    search.delete()


def set_active(search, is_active):
    search.is_active = is_active
    search.save(update_fields=["is_active", "updated_at"])
    is_talent_search = isinstance(search, EmployerTalentSearch)
    AuditLog.objects.create(
        actor=search.employer.owner if is_talent_search else search.student,
        action=("talent_search" if is_talent_search else "opportunity_search")
        + (".activated" if is_active else ".deactivated"),
        target_type=search.__class__.__name__,
        target_id=str(search.pk),
        metadata={},
    )
    return search


# --- Matching (reuses the canonical discovery filters, never a second
# implementation of what "matches" means) ---


def profile_matches_criteria(profile, criteria):
    """Whether `profile` currently satisfies `criteria` — bounded to a
    single-row existence check against the exact same canonical
    queryset talent discovery itself is built on, plus the two
    Python-only post-filters (`employment_interest`/`min_completeness`)
    `filter_and_sort_talent` also applies, since those aren't
    queryset-expressible (see students/queries.py)."""
    queryset = discoverable_profiles_queryset().filter(pk=profile.pk)
    queryset, _ = filter_talent_queryset(queryset, criteria)
    if not queryset.exists():
        return False

    employment_interest = criteria.get("employment_interest") or ""
    if employment_interest and employment_interest not in profile.employment_interest:
        return False

    min_completeness = criteria.get("min_completeness")
    if min_completeness is not None and profile.profile_completeness() < min_completeness:
        return False

    return True


def opportunity_matches_criteria(opportunity, criteria):
    """`published_queryset()` (the same base every public discovery page
    already uses) does not itself exclude a suspended employer's
    opportunities — nothing currently retroactively hides them from
    public browse when an employer is suspended, so that isn't a rule
    this function can inherit for free. Section 14 of the Phase 3.8
    brief is explicit that alerts specifically must never fire for a
    suspended employer's opportunity, so that one additional check is
    made here rather than changing the shared discovery queryset (which
    would change unrelated, already-tested public-browse behavior)."""
    if opportunity.employer.verification_status == Employer.VerificationStatus.SUSPENDED:
        return False
    queryset = filter_opportunities(published_queryset().filter(pk=opportunity.pk), criteria)
    return queryset.exists()


# --- Alert evaluation (Section 12-15: triggered from a controlled,
# single-record event — never a periodic all-users x all-searches scan) ---


def evaluate_candidate_saved_searches(profile):
    """Called once, from a controlled service-layer event (a student
    becoming newly discoverable — see students/web_views.py and
    students/views.py), never from a per-profile-edit signal or a
    periodic job. Bounded to O(active talent searches), not
    O(students x searches): this evaluates *one* student against every
    currently active search, the opposite direction from the unbounded
    anti-pattern the Phase 3.8 brief explicitly warns against."""
    searches = EmployerTalentSearch.objects.filter(is_active=True).select_related(
        "employer", "employer__owner"
    )
    for search in searches:
        if search.employer.is_suspended:
            continue
        if not profile_matches_criteria(profile, search.criteria):
            continue
        notify_talent_search_match(search, profile)


def evaluate_opportunity_saved_searches(opportunity):
    """Mirror of the above, triggered once when an opportunity is newly
    published (see opportunities/services.py::transition_opportunity_status).
    Bounded to O(active opportunity searches)."""
    searches = StudentOpportunitySearch.objects.filter(is_active=True).select_related("student")
    for search in searches:
        if not search.student.is_active:
            continue
        if not opportunity_matches_criteria(opportunity, search.criteria):
            continue
        notify_opportunity_search_match(search, opportunity)


def check_new_discoverable_student(profile, was_discoverable_before):
    """Call this after saving a `StudentProfile` update, with
    `was_discoverable_before` captured from the *pre-save* state (see
    students/web_views.py and students/views.py for the two call
    sites). Only a false -> true transition evaluates saved searches —
    Section 12's explicit "do not alert on every profile edit"
    requirement, made structural rather than something a caller could
    forget: every other kind of edit (already-discoverable staying
    discoverable, or becoming non-discoverable) is a no-op here."""
    if was_discoverable_before:
        return
    if not is_currently_discoverable(profile):
        return
    evaluate_candidate_saved_searches(profile)
