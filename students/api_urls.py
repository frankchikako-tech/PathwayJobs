from django.urls import path

from . import talent_views, views

urlpatterns = [
    # Talent discovery (Phase 2.6) — under /talent/, deliberately separate
    # from /students/<username>/ (the public-profile path, Phase 2.5) and
    # from /employers/me/opportunities/.../applicants/ (the
    # employer-via-application path, Phase 2.4). See ARCHITECTURE.md.
    path("talent/", talent_views.TalentDiscoveryAPIView.as_view(), name="api-talent-discover"),
    path(
        "talent/saved/",
        talent_views.SavedCandidateListAPIView.as_view(),
        name="api-talent-saved-list",
    ),
    path(
        "talent/<str:username>/save/",
        talent_views.SaveCandidateAPIView.as_view(),
        name="api-talent-save",
    ),
    path(
        "talent/<str:username>/unsave/",
        talent_views.UnsaveCandidateAPIView.as_view(),
        name="api-talent-unsave",
    ),
    path("students/me/", views.MyProfileView.as_view(), name="api-my-student-profile"),
    path(
        "students/me/education/",
        views.EducationListCreateView.as_view(),
        name="api-my-education-list",
    ),
    path(
        "students/me/education/<int:pk>/",
        views.EducationDetailView.as_view(),
        name="api-my-education-detail",
    ),
    path(
        "students/me/projects/", views.ProjectListCreateView.as_view(), name="api-my-project-list"
    ),
    path(
        "students/me/projects/<int:pk>/",
        views.ProjectDetailView.as_view(),
        name="api-my-project-detail",
    ),
    path(
        "students/me/experience/",
        views.ExperienceListCreateView.as_view(),
        name="api-my-experience-list",
    ),
    path(
        "students/me/experience/<int:pk>/",
        views.ExperienceDetailView.as_view(),
        name="api-my-experience-detail",
    ),
    path(
        "students/me/certifications/",
        views.CertificationListCreateView.as_view(),
        name="api-my-certification-list",
    ),
    path(
        "students/me/certifications/<int:pk>/",
        views.CertificationDetailView.as_view(),
        name="api-my-certification-detail",
    ),
    path(
        "students/me/skills/", views.StudentSkillListCreateView.as_view(), name="api-my-skill-list"
    ),
    path(
        "students/me/skills/<int:pk>/",
        views.StudentSkillDetailView.as_view(),
        name="api-my-skill-detail",
    ),
    path(
        "students/<str:username>/",
        views.PublicStudentProfileAPIView.as_view(),
        name="api-public-student-profile",
    ),
]
