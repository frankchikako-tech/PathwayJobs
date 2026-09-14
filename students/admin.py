from django.contrib import admin

from .models import Certification, Education, Experience, Project, StudentProfile, StudentSkill

admin.site.register(StudentProfile)
admin.site.register(Education)
admin.site.register(StudentSkill)
admin.site.register(Project)
admin.site.register(Experience)
admin.site.register(Certification)
