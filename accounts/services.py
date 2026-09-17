import re
import unicodedata

from django.db import IntegrityError, transaction

from core.models import AuditLog

from .emails import send_welcome_email
from .models import User

# Django's own UnicodeUsernameValidator (AbstractUser.username) already
# permits raw Unicode letters — but a *generated* username is nicer kept
# plain ASCII (matches the brief's own "frank_chika_ukeje" example, and
# avoids visually-confusable-Unicode lookalikes in something used as a
# public identity/URL slug throughout this app). `unicodedata.normalize
# ("NFKD", ...)` decomposes an accented character into its base letter
# plus a separate combining-mark codepoint (é -> e + ´); encoding to
# ASCII with errors="ignore" then drops the now-detached combining marks,
# leaving the plain base letter — no extra dependency (e.g. `unidecode`)
# needed for the common accented-Latin case this product actually sees.
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
MAX_USERNAME_LENGTH = User._meta.get_field("username").max_length  # 150, read from the model
# Leaves room for "_" + a 3-digit disambiguating suffix (_2.._999) without
# ever exceeding MAX_USERNAME_LENGTH — see unique_student_username below.
_BASE_TRUNCATE_LENGTH = MAX_USERNAME_LENGTH - 4


def _normalize_name_part(value):
    value = unicodedata.normalize("NFKD", value or "")
    value = value.encode("ascii", "ignore").decode("ascii")
    value = _NON_ALNUM.sub("_", value.strip().lower()).strip("_")
    return value


def generate_username_base(first_name, middle_name, last_name):
    """first_name + middle_name + last_name, normalized and joined with
    `_` — e.g. ("Frank", "Chika", "Ukeje") -> "frank_chika_ukeje". Blank
    parts (middle name is optional) are simply skipped, never leaving a
    double underscore. Falls back to a plain, honest default if every
    part normalizes away to nothing (e.g. a name using a script with no
    ASCII transliteration here) — never an empty or all-underscore
    username."""
    parts = [
        _normalize_name_part(first_name),
        _normalize_name_part(middle_name),
        _normalize_name_part(last_name),
    ]
    base = "_".join(p for p in parts if p)
    return base[:_BASE_TRUNCATE_LENGTH] or "student"


MAX_USERNAME_ATTEMPTS = 9999  # pathological input only; a real name never gets close


class DuplicateEmailError(Exception):
    pass


def create_student_user(*, first_name, middle_name, last_name, email, password):
    """The only place a student account (and its username) is created —
    never accepted from the client (see
    accounts/forms.py::StudentRegistrationForm and
    accounts/serializers.py::StudentRegisterSerializer, neither of which
    has a `username` field at all). Two students can genuinely share a
    full name; this never fails registration over it, instead trying
    `base`, then `base_2`, `base_3`, ... A real database uniqueness
    guarantee on every attempt — `User.objects.create(...)` itself,
    catching `IntegrityError` and retrying with the next suffix — not a
    `.exists()` pre-check followed by a separate insert, which can never
    by itself rule out two concurrent registrations landing on the same
    candidate username at once. The same "create and catch the
    constraint violation" pattern `applications.services.
    create_application` already established, for exactly the same
    concurrency reason.

    Checks email uniqueness explicitly first (rather than letting it
    surface as an `IntegrityError` inside the retry loop below) so a
    duplicate email can never be misread as a username collision and
    silently burn through the whole retry budget before failing with the
    wrong error — callers normally never hit this anyway, since both
    `StudentRegistrationForm` and `StudentRegisterSerializer` already
    validate email uniqueness through Django's/DRF's own standard
    unique-field validation before calling this at all."""
    if User.objects.filter(email=email).exists():
        raise DuplicateEmailError("A user with this email already exists.")

    base = generate_username_base(first_name, middle_name, last_name)
    for suffix in range(1, MAX_USERNAME_ATTEMPTS + 1):
        candidate = base if suffix == 1 else f"{base}_{suffix}"
        try:
            with transaction.atomic():
                user = User.objects.create(
                    username=candidate,
                    email=email,
                    first_name=first_name,
                    middle_name=middle_name or "",
                    last_name=last_name,
                    role=User.Role.STUDENT,
                )
                user.set_password(password)
                user.save(update_fields=["password"])
        except IntegrityError:
            continue
        # Only after the transaction above has actually committed — a
        # welcome email for a row that then rolled back would be worse
        # than not sending one at all.
        send_welcome_email(user.email, user.full_name)
        return user
    raise ValueError("Could not generate a unique username.")


class AlreadySuspendedError(Exception):
    pass


class NotSuspendedError(Exception):
    pass


def suspend_user(user: User, actor, reason: str) -> User:
    """Reuses Django's own `is_active` rather than a new field — both DRF's
    TokenAuthentication and Django's session ModelBackend already reject an
    inactive user on their very next request, project-wide, with no
    additional per-view code. Historical rows (applications, evidence,
    experience records, audit history, etc.) are untouched: this only ever
    flips one boolean plus writes an audit entry."""
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("A reason is required to suspend an account.")
    if not user.is_active:
        raise AlreadySuspendedError("This account is already suspended.")

    user.is_active = False
    user.save(update_fields=["is_active"])

    AuditLog.objects.create(
        actor=actor,
        action="user.suspended",
        target_type="User",
        target_id=str(user.pk),
        metadata={"reason": reason},
    )
    return user


def reactivate_user(user: User, actor) -> User:
    if user.is_active:
        raise NotSuspendedError("This account is not currently suspended.")

    user.is_active = True
    user.save(update_fields=["is_active"])

    AuditLog.objects.create(
        actor=actor,
        action="user.reactivated",
        target_type="User",
        target_id=str(user.pk),
        metadata={},
    )
    return user
