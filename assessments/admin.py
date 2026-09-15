from django.contrib import admin

from .models import Assessment, AssessmentAttempt, AssessmentQuestion, AssessmentResponse

admin.site.register(Assessment)
admin.site.register(AssessmentQuestion)
admin.site.register(AssessmentAttempt)
admin.site.register(AssessmentResponse)
