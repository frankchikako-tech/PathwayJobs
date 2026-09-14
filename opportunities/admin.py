from django.contrib import admin

from .models import Opportunity, Skill

admin.site.register(Skill)
admin.site.register(Opportunity)
