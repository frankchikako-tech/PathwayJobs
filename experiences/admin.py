from django.contrib import admin

from .models import ExperienceParticipation, ExperienceTask, TaskSubmission

admin.site.register(ExperienceTask)
admin.site.register(ExperienceParticipation)
admin.site.register(TaskSubmission)
