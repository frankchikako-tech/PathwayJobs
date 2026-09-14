from django.contrib import admin

from .models import Application, ApplicationNote

admin.site.register(Application)
admin.site.register(ApplicationNote)
