"""Admin configuration for TimeOff."""

from django.contrib import admin
from django.utils.safestring import SafeString
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from ..models import TimeOff
from .badges import pill


@admin.register(TimeOff)
class TimeOffAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "type",
        "start_date",
        "end_date",
        "duration_days",
        "status_badge",
    )
    list_filter = ("type", "start_date", "end_date")
    search_fields = ("title", "notes")
    date_hierarchy = "start_date"
    ordering = ("-start_date",)

    fieldsets = (
        (
            None,
            {
                "fields": ("title", "type", "start_date", "end_date"),
            },
        ),
        (
            gettext_lazy("Additional Information"),
            {
                "fields": ("notes",),
                "classes": ("collapse",),
            },
        ),
    )

    @admin.display(description=gettext_lazy("Status"))
    def status_badge(self, obj: TimeOff) -> SafeString:
        """Display colored status badge"""
        if obj.is_current:
            return pill(f"🏖️ {_('Currently Off')}", "green")
        if obj.is_upcoming:
            return pill(f"📅 {_('Upcoming')}", "blue")
        return pill(f"✅ {_('Past')}", "gray")
