from django.urls import path

from . import evidence_views, intelligence_views, talent_views, views

urlpatterns = [
    # Employer Talent Intelligence (Phase 3.2) — nested under the
    # employer's own opportunity, same URL-ownership convention as
    # assessments/experiences contributing paths under this same prefix.
    path(
        "employers/me/opportunities/<int:pk>/candidates/<int:student_pk>/intelligence/",
        intelligence_views.CandidateIntelligenceAPIView.as_view(),
        name="api-candidate-intelligence",
    ),
    path(
        "employers/me/opportunities/<int:pk>/compare/",
        intelligence_views.CandidateComparisonAPIView.as_view(),
        name="api-candidate-comparison",
    ),
    # Evidence-Based Opportunity Matching (Phase 3.5) — a student's own
    # match against one opportunity, reusing the same intelligence layer.
    path(
        "students/me/opportunities/<int:pk>/match/",
        intelligence_views.MyOpportunityMatchAPIView.as_view(),
        name="api-my-opportunity-match",
    ),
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
        "students/<str:username>/evidence/",
        evidence_views.StudentEvidenceAPIView.as_view(),
        name="api-student-evidence-profile",
    ),
    path(
        "students/<str:username>/",
        views.PublicStudentProfileAPIView.as_view(),
        name="api-public-student-profile",
    ),
]
