from django.contrib import admin

from .models import EvidenceVerification


@admin.register(EvidenceVerification)
class EvidenceVerificationAdmin(admin.ModelAdmin):
    """Browsing only — mirrors employers/admin.py's bare `register()` for
    Employer: the actual verify/revoke actions happen through the staff
    API (verification/views.py), not through Django admin forms, exactly
    like employer verification already works. list_filter/search_fields
    just make that browsing usable at any real record count."""

    list_display = ("id", "source_type", "level", "status", "verified_by", "verified_at")
    list_filter = ("source_type", "level", "status")
    search_fields = ("notes", "revocation_reason")
    readonly_fields = [f.name for f in EvidenceVerification._meta.fields]

    # View-only: creation always goes through verify_independently()
    # (which enforces method/source-type validity and writes the audit
    # log), and mutation always goes through revoke_verification() (which
    # requires a reason and writes its own audit log) — an admin add/change
    # form bypasses both, so neither is offered here.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
