from django.contrib import admin

from artifacts.models import Artifact
from bots.admin_links import open_in_new_tab


@admin.register(Artifact)
class ArtifactAdmin(admin.ModelAdmin):
    list_display = (
        "__str__",
        "workspace",
        "created_by",
        "workspace_access",
        "public_access",
        "updated_at",
    )
    list_select_related = ("workspace__created_by", "created_by")
    list_filter = ("workspace_access", "public_access")
    search_fields = ("title", "description", "artifact_id")
    autocomplete_fields = (
        "workspace",
        "created_by",
        "parent",
    )
    readonly_fields = (
        "artifact_id",
        "url",
        "created_at",
        "updated_at",
    )

    @admin.display(description="Address")
    def url(self, obj: Artifact):
        url = obj.get_app_url()
        return open_in_new_tab(url, label=url)
