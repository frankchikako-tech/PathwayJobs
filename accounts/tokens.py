from django.contrib.auth.tokens import PasswordResetTokenGenerator


class EmailVerificationTokenGenerator(PasswordResetTokenGenerator):
    """Stateless, HMAC-signed tokens for the "verify your email" link —
    the same mechanism (and the same library class) Django's own password
    reset flow uses, not a hand-rolled scheme and not an extra DB column
    to store/expire. Including `email_verified` in the hash is what makes
    a token single-use without tracking anything: once a link is clicked
    and the flag flips to True, the hash this same token was signed
    against no longer matches, so a reused or forwarded link is rejected
    on its own, the same way Django's default generator invalidates a
    password-reset link the moment the password actually changes."""

    def _make_hash_value(self, user, timestamp):
        return f"{user.pk}{user.email}{user.email_verified}{timestamp}"


email_verification_token = EmailVerificationTokenGenerator()
