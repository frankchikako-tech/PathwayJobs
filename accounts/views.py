from django.contrib.auth import login
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views import View
from rest_framework import generics, permissions, status
from rest_framework.authtoken.models import Token
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .forms import EmployerRegistrationForm, StudentRegistrationForm
from .models import User
from .serializers import EmployerRegisterSerializer, StudentRegisterSerializer, UserSerializer

_ROLE_SERIALIZERS = {
    User.Role.STUDENT: StudentRegisterSerializer,
    User.Role.EMPLOYER: EmployerRegisterSerializer,
}


class RegisterView(generics.CreateAPIView):
    """Public registration. Restricted to student/employer roles — admin
    accounts are never self-service, keeping the highest-privilege role
    off the public API surface entirely. `role` picks which serializer
    handles the request — student registration never has a `username`
    field to spoof at all (see StudentRegisterSerializer); employer
    registration is unchanged by Phase 4.2."""

    queryset = User.objects.all()
    permission_classes = [permissions.AllowAny]

    def get_serializer_class(self):
        serializer_class = _ROLE_SERIALIZERS.get(self.request.data.get("role"))
        if serializer_class is None:
            raise ValidationError({"role": ["Must be 'student' or 'employer'."]})
        return serializer_class

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        token, _ = Token.objects.get_or_create(user=user)
        return Response(
            {"user": UserSerializer(user).data, "token": token.key},
            status=status.HTTP_201_CREATED,
        )


_ROLE_FORMS = {
    User.Role.STUDENT: StudentRegistrationForm,
    User.Role.EMPLOYER: EmployerRegistrationForm,
}


class RegisterPageView(View):
    """Browser registration. Two genuinely different forms behind one
    URL/view (`register-page`, unchanged, so every existing link to it
    keeps working) — a student registers with a name (username generated
    server-side, see accounts/services.py), an employer still registers
    with a username, exactly as before this phase. `role` (from the query
    string on GET, from POST data on submit) selects which; with no valid
    role selected at all, this renders a plain "which are you"
    role-picker instead of a form — never a generic form accepting an
    arbitrary `role` value, which is also what keeps `role=admin` (or
    any other junk) from doing anything but re-showing that picker."""

    template_name = "registration/register.html"

    def get(self, request):
        role = request.GET.get("role")
        form_class = _ROLE_FORMS.get(role)
        if form_class is None:
            return render(request, self.template_name, {"role": None})
        return render(request, self.template_name, {"role": role, "form": form_class()})

    def post(self, request):
        role = request.POST.get("role")
        form_class = _ROLE_FORMS.get(role)
        if form_class is None:
            return render(request, self.template_name, {"role": None})

        form = form_class(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"role": role, "form": form})

        user = form.save()
        login(request, user)
        if user.role == User.Role.EMPLOYER:
            return redirect(reverse_lazy("company-profile-edit"))
        return redirect(reverse_lazy("home"))


class MeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)
