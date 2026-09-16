"""Saved talent/opportunity searches and their alert-triggering (Phase
3.8). Both models store *criteria*, a small validated JSON dict shaped
exactly like the query-string params the existing canonical discovery
filters (`students.queries.filter_talent_queryset`,
`opportunities.queries.filter_opportunities`) already accept — see
`saved_searches/criteria.py` for the validation schema and
`saved_searches/services.py` for why this means zero second search
implementation exists here, only a thin evaluate-one-record layer over
the exact same filters talent discovery/opportunity discovery already
use.
"""

from django.conf import settings
from django.db import models

from employers.models import Employer


class EmployerTalentSearch(models.Model):
    """An employer's saved talent-discovery filter. Deliberately separate
    from `students.SavedCandidate` (a private bookmark of one specific
    student, with no alerting behavior) — this is "tell me when a NEW
    student matches," not "remember this student." See
    ARCHITECTURE.md's "Talent Alerts & Saved Searches" for the full
    reasoning."""

    employer = models.ForeignKey(Employer, on_delete=models.CASCADE, related_name="talent_searches")
    name = models.CharField(max_length=100)
    # Validated shape, never trusted as arbitrary JSON — see
    # saved_searches/criteria.py::TalentSearchCriteriaSerializer, the one
    # place this dict's schema is defined and enforced.
    criteria = models.JSONField(default=dict)
    # Bumped on every criteria edit. Part of the notification event key
    # (see services.py) so editing a search's criteria is treated as a
    # new search definition for alerting purposes — a student who already
    # triggered an alert under the old criteria can trigger a fresh one
    # under the new criteria, without a second "have we alerted before"
    # tracking table.
    criteria_version = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [
            models.Index(fields=["employer", "is_active"]),
            models.Index(fields=["is_active"]),
        ]

    def __str__(self):
        return f"{self.employer.name} — {self.name}"


class StudentOpportunitySearch(models.Model):
    """A student's saved opportunity-discovery filter — the mirror of
    `EmployerTalentSearch` on the other side of the platform."""

    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="opportunity_searches"
    )
    name = models.CharField(max_length=100)
    criteria = models.JSONField(default=dict)
    criteria_version = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [
            models.Index(fields=["student", "is_active"]),
            models.Index(fields=["is_active"]),
        ]

    def __str__(self):
        return f"{self.student.username} — {self.name}"
