from rest_framework import permissions


class IsAdminRole(permissions.BasePermission):
    """Grants access only to authenticated users with the admin role.

    Deliberately checks the application-level `role` field rather than
    Django's `is_staff`/`is_superuser` — those control the separate Django
    admin site, not PathwayJobs's own moderation permissions.
    """

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.role == user.Role.ADMIN)


class IsEmployerRole(permissions.BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.role == user.Role.EMPLOYER)


class IsStudentRole(permissions.BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.role == user.Role.STUDENT)
