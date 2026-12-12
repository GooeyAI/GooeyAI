from __future__ import annotations

from fastapi import HTTPException

from app_users.models import AppUser
from bots.models import SavedRun
from daras_ai_v2 import icons

DEFAULT_SURFACE = SavedRun.Surface.run


# tab order - roughly how often a workspace looks at each, admin-only ones last
SURFACE_ORDER: list[SavedRun.Surface] = [
    SavedRun.Surface.run,
    SavedRun.Surface.deployment,
    SavedRun.Surface.builder_child,
    SavedRun.Surface.tool_call,
    SavedRun.Surface.api,
    SavedRun.Surface.analysis,
    SavedRun.Surface.bulk,
    SavedRun.Surface.export,
    SavedRun.Surface.builder_prompt,
    SavedRun.Surface.internal,
]

# tab names, where they differ from `Surface.label`; the rest fall through
SURFACE_LABELS: dict[SavedRun.Surface, str] = {
    SavedRun.Surface.run: "Runs",
    SavedRun.Surface.deployment: "Deployed Chats",
    SavedRun.Surface.builder_child: "Ask Gooey",
    SavedRun.Surface.tool_call: "Tools",
    SavedRun.Surface.export: "Exports",
}

SURFACE_ICONS: dict[SavedRun.Surface, str] = {
    SavedRun.Surface.run: icons.run,
    SavedRun.Surface.deployment: (
        f'<img width="16" height="16" style="margin-top: -3px"'
        f' src="{icons.integrations_img}" alt="Deployed">'
    ),
    SavedRun.Surface.builder_child: icons.sparkles,
    SavedRun.Surface.tool_call: "🛠️",
    SavedRun.Surface.api: icons.api,
    SavedRun.Surface.analysis: '<i class="fa-regular fa-chart-line"></i>',
    SavedRun.Surface.bulk: "🦾",
    SavedRun.Surface.export: icons.download_solid,
    SavedRun.Surface.builder_prompt: icons.sparkles,
    SavedRun.Surface.internal: icons.code,
}


# surfaces only shown to (and accessible by) Gooey admins
ADMIN_ONLY_SURFACES: set[SavedRun.Surface] = {
    SavedRun.Surface.builder_prompt,
    SavedRun.Surface.internal,
}

# surfaces where any workspace member can list teammates' runs; elsewhere only Gooey admins can.
# Tools stays private: a tool call made from someone's Ask Gooey run can carry sensitive data.
WORKSPACE_SHARED_SURFACES: set[SavedRun.Surface] = {
    SavedRun.Surface.deployment,
    SavedRun.Surface.api,
    SavedRun.Surface.analysis,
    SavedRun.Surface.export,
}


def parse_surface(slug: str | None) -> SavedRun.Surface:
    if not slug:
        return DEFAULT_SURFACE
    try:
        return SavedRun.Surface[slug]
    except KeyError:
        raise HTTPException(status_code=404)


def surface_label(surface: SavedRun.Surface) -> str:
    return SURFACE_LABELS.get(surface) or surface.label


def visible_surfaces(user: AppUser | None) -> list[SavedRun.Surface]:
    if user and user.is_admin():
        return list(SURFACE_ORDER)
    return [s for s in SURFACE_ORDER if s not in ADMIN_ONLY_SURFACES]


def can_list_workspace_runs(user: AppUser, surface: SavedRun.Surface) -> bool:
    return user.is_admin() or surface in WORKSPACE_SHARED_SURFACES
