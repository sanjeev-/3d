from django.contrib import admin

from .models import Membership, Org

admin.site.register(Org)
admin.site.register(Membership)
