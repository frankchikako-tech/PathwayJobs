from django.urls import path

from . import evidence_web_views, intelligence_web_views, talent_web_views, web_views
from .forms import CertificationForm, EducationForm, ExperienceForm, ProjectForm
from .models import Certification, Education, Experience, Project

urlpatterns = [
    # Employer Talent Intelligence (Phase 3.2) — nested under the
    # employer's own opportunity, same convention as
    # opportunities/<pk>/experience/... and opportunities/<pk>/assessment/....
    path(
        "opportunities/<int:pk>/candidates/<int:student_pk>/intelligence/",
        intelligence_web_views.CandidateIntelligenceView.as_view(),
        name="candidate-intelligence",
    ),
    path(
        "opportunities/<int:pk>/compare/",
        intelligence_web_views.ComparisonSelectView.as_view(),
        name="comparison-select",
    ),
    path(
        "opportunities/<int:pk>/compare/results/",
        intelligence_web_views.CandidateComparisonView.as_view(),
        name="candidate-comparison",
    ),
    # Evidence-Based Opportunity Matching (Phase 3.5) — a student's own
    # match against one opportunity.
    path(
        "opportunities/<int:pk>/match/",
        intelligence_web_views.MyOpportunityMatchView.as_view(),
        name="my-opportunity-match",
    ),
    path("student/dashboard/", web_views.StudentDashboardView.as_view(), name="student-dashboard"),
    path("profile/", web_views.StudentProfileEditView.as_view(), name="profile-edit"),
    path(
        "students/<str:username>/",
        web_views.PublicStudentProfileView.as_view(),
        name="student-public-profile",
    ),
    # Evidence Profile (Phase 3.0) — one URL for every viewer, mirroring
    # the public profile route above. See students/evidence.py.
    path(
        "students/<str:username>/evidence/",
        evidence_web_views.StudentEvidenceProfileView.as_view(),
        name="student-evidence-profile",
    ),
    path(
        "profile/evidence/",
        evidence_web_views.MyEvidenceProfileView.as_view(),
        name="my-evidence-profile",
    ),
    # Employer talent discovery (Phase 2.6) — under /talent/, a separate
    # path/authorization concept from /students/<username>/ above. See
    # ARCHITECTURE.md.
    path("talent/", talent_web_views.TalentDiscoveryView.as_view(), name="talent-discover"),
    path(
        "talent/saved/",
        talent_web_views.SavedCandidatesListView.as_view(),
        name="talent-saved-list",
    ),
    path(
        "talent/<str:username>/save/",
        talent_web_views.SaveCandidateView.as_view(),
        name="talent-save",
    ),
    path(
        "talent/<str:username>/unsave/",
        talent_web_views.UnsaveCandidateView.as_view(),
        name="talent-unsave",
    ),
    # Skills — single page (add form + list), no separate create page.
    path("profile/skills/", web_views.StudentSkillListView.as_view(), name="skills-list"),
    path(
        "profile/skills/<int:pk>/delete/",
        web_views.StudentSkillDeleteView.as_view(),
        name="skill-delete",
    ),
    # Education
    path(
        "profile/education/",
        web_views.SectionListView.as_view(
            model=Education, template_name="students/education_list.html", section_label="Education"
        ),
        name="education-list",
    ),
    path(
        "profile/education/add/",
        web_views.SectionCreateEditView.as_view(
            model=Education,
            form_class=EducationForm,
            list_url_name="education-list",
            section_label="Education",
        ),
        name="education-add",
    ),
    path(
        "profile/education/<int:pk>/edit/",
        web_views.SectionCreateEditView.as_view(
            model=Education,
            form_class=EducationForm,
            list_url_name="education-list",
            section_label="Education",
        ),
        name="education-edit",
    ),
    path(
        "profile/education/<int:pk>/delete/",
        web_views.SectionDeleteView.as_view(model=Education, list_url_name="education-list"),
        name="education-delete",
    ),
    # Projects
    path(
        "profile/projects/",
        web_views.SectionListView.as_view(
            model=Project, template_name="students/project_list.html", section_label="Project"
        ),
        name="project-list",
    ),
    path(
        "profile/projects/add/",
        web_views.SectionCreateEditView.as_view(
            model=Project,
            form_class=ProjectForm,
            list_url_name="project-list",
            section_label="Project",
        ),
        name="project-add",
    ),
    path(
        "profile/projects/<int:pk>/edit/",
        web_views.SectionCreateEditView.as_view(
            model=Project,
            form_class=ProjectForm,
            list_url_name="project-list",
            section_label="Project",
        ),
        name="project-edit",
    ),
    path(
        "profile/projects/<int:pk>/delete/",
        web_views.SectionDeleteView.as_view(model=Project, list_url_name="project-list"),
        name="project-delete",
    ),
    # Experience
    path(
        "profile/experience/",
        web_views.SectionListView.as_view(
            model=Experience,
            template_name="students/experience_list.html",
            section_label="Experience",
        ),
        name="experience-list",
    ),
    path(
        "profile/experience/add/",
        web_views.SectionCreateEditView.as_view(
            model=Experience,
            form_class=ExperienceForm,
            list_url_name="experience-list",
            section_label="Experience",
        ),
        name="experience-add",
    ),
    path(
        "profile/experience/<int:pk>/edit/",
        web_views.SectionCreateEditView.as_view(
            model=Experience,
            form_class=ExperienceForm,
            list_url_name="experience-list",
            section_label="Experience",
        ),
        name="experience-edit",
    ),
    path(
        "profile/experience/<int:pk>/delete/",
        web_views.SectionDeleteView.as_view(model=Experience, list_url_name="experience-list"),
        name="experience-delete",
    ),
    # Certifications
    path(
        "profile/certifications/",
        web_views.SectionListView.as_view(
            model=Certification,
            template_name="students/certification_list.html",
            section_label="Certification",
        ),
        name="certification-list",
    ),
    path(
        "profile/certifications/add/",
        web_views.SectionCreateEditView.as_view(
            model=Certification,
            form_class=CertificationForm,
            list_url_name="certification-list",
            section_label="Certification",
        ),
        name="certification-add",
    ),
    path(
        "profile/certifications/<int:pk>/edit/",
        web_views.SectionCreateEditView.as_view(
            model=Certification,
            form_class=CertificationForm,
            list_url_name="certification-list",
            section_label="Certification",
        ),
        name="certification-edit",
    ),
    path(
        "profile/certifications/<int:pk>/delete/",
        web_views.SectionDeleteView.as_view(
            model=Certification, list_url_name="certification-list"
        ),
        name="certification-delete",
    ),
]
