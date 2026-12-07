"""Admin configuration for ServiceType."""

from django.contrib import admin
from django.utils.safestring import SafeString
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from ..models import ServiceType
from .badges import label


@admin.register(ServiceType)
class ServiceTypeAdmin(admin.ModelAdmin):
    list_display = ["code", "name", "practice_scope", "default_duration", "is_group"]
    list_filter = ["practice"]
    search_fields = ["code", "name"]

    fieldsets = (
        (
            gettext_lazy("Service Type"),
            {"fields": ("code", "name", "name_de", "name_en", "practice")},
        ),
        (gettext_lazy("Settings"), {"fields": ("default_duration", "is_group")}),
    )

    @admin.display(description=gettext_lazy("Scope"))
    def practice_scope(self, obj: ServiceType) -> str | SafeString:
        if obj.practice:
            return obj.practice.name
        return label(f"🌍 {_('GLOBAL')}", "blue", bold=True)
