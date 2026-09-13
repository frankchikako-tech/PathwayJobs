from django.contrib.auth import login
from django.urls import reverse_lazy
from django.views.generic import FormView
from rest_framework import generics, permissions
from rest_framework.authtoken.models import Token
from rest_framework.response import Response
from rest_framework.views import APIView

from .forms import WebRegistrationForm
from .models import User
from .serializers import RegisterSerializer, UserSerializer


class RegisterView(generics.CreateAPIView):
    """Public registration. Restricted to student/employer roles — see
    RegisterSerializer for why admin accounts can never be created here."""

    queryset = User.objects.all()
    serializer_class = RegisterSerializer
    permission_classes = [permissions.AllowAny]

    def create(self, request, *args, **kwargs):
        response = super().create(request, *args, **kwargs)
        user = User.objects.get(pk=response.data["id"])
        token, _ = Token.objects.get_or_create(user=user)
        response.data = {"user": UserSerializer(user).data, "token": token.key}
        return response


class RegisterPageView(FormView):
    """Browser registration: creates the user, logs them in via a session
    (not a token — see settings.py for why the web UI uses sessions), then
    routes them based on role. Employers land on the profile-creation page
    since the dashboard needs a company profile to show."""

    template_name = "registration/register.html"
    form_class = WebRegistrationForm
    success_url = reverse_lazy("home")

    def form_valid(self, form):
        user = form.save()
        login(self.request, user)
        if user.role == User.Role.EMPLOYER:
            self.success_url = reverse_lazy("company-profile-edit")
        return super().form_valid(form)


class MeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)
