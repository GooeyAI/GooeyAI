import json


import gooey_gui as gui
from daras_ai_v2 import icons
from daras_ai_v2.fastapi_tricks import get_route_path
from daras_ai_v2.field_render import field_desc, field_title
from daras_ai_v2.variables_widget import variables_input
from managed_secrets.widgets import edit_secret_button_with_dialog
from recipes.Functions import CodeLanguages, FunctionsPage
from routers.artifacts import artifact_options_route
from workspaces.models import Workspace


def render_variables(page: FunctionsPage) -> None:
    variables_input(
        template_keys=["code"],
        allow_add=True,
        description="Pass custom parameters to your function and access the parent workflow data. "
        "Variables will be passed down as the first argument to your anonymous JS function.",
        exclude=page.fields_to_save(),
    )

    match gui.session_state.get("language"):
        case CodeLanguages.python.name:
            gui.code_editor(
                label="##### " + field_title(page.RequestModel, "python_requirements"),
                key="python_requirements",
                style=dict(maxHeight="50vh"),
                help=field_desc(page.RequestModel, "python_requirements"),
            )
        case CodeLanguages.javascript.name:
            render_package_json_editor(
                label="##### " + field_title(page.RequestModel, "package_json"),
                help=field_desc(page.RequestModel, "package_json"),
            )
        case CodeLanguages.bash.name:
            packages = gui.text_input(
                "###### " + field_title(page.RequestModel, "apt_install"),
                help=field_desc(page.RequestModel, "apt_install"),
                value=" ".join(gui.session_state.get("apt_install") or []),
                key="apt_install:input",
                placeholder="ffmpeg imagemagick",
            )
            names = packages.replace(",", " ").split()
            gui.session_state["apt_install"] = names or None

    if gui.session_state.get("language") != CodeLanguages.javascript.name:
        render_mounts()

    options = set(gui.session_state.get("secrets") or [])
    with gui.div(className="d-flex align-items-center gap-3 mb-2"):
        gui.markdown(
            "###### "
            + '<i class="fa-regular fa-shield-keyhole"></i> '
            + field_title(page.RequestModel, "secrets"),
            help=field_desc(page.RequestModel, "secrets"),
            unsafe_allow_html=True,
        )
        try:
            workspace = page.current_workspace
        except Workspace.DoesNotExist:
            pass
        else:
            edit_secret_button_with_dialog(
                workspace,
                page.request.user,
                trigger_label=f"{icons.add} Add",
                trigger_type="tertiary",
                trigger_className="p-1 mb-2",
            )
            options |= set(
                workspace.managed_secrets.order_by("-created_at").values_list(
                    "name", flat=True
                )
            )
    with gui.div(className="font-monospace"):
        gui.multiselect(
            label="",
            options=list(options),
            key="secrets",
            allow_none=True,
        )


def render_mounts() -> None:
    gui.checkbox(
        "###### " + field_title(FunctionsPage.RequestModel, "mount_files"),
        help=field_desc(FunctionsPage.RequestModel, "mount_files"),
        key="mount_files",
    )
    gui.multiselect(
        label="###### " + field_title(FunctionsPage.RequestModel, "artifacts"),
        help=field_desc(FunctionsPage.RequestModel, "artifacts"),
        # the rest, and their titles, come from options_url
        options=gui.session_state.get("artifacts") or [],
        key="artifacts",
        allow_none=True,
        options_url=get_route_path(artifact_options_route),
    )


def render_package_json_editor(*, label: str, help: str) -> None:
    package_json = gui.session_state.get("package_json")
    if package_json:
        try:
            default_value = json.dumps(package_json, indent=2)
        except TypeError:
            default_value = str(package_json)
    else:
        default_value = ""
    json_str = gui.code_editor(
        label=label,
        key="package_json:editor",
        language="json",
        value=default_value,
        style=dict(maxHeight="50vh"),
        help=help,
    )
    if not json_str.strip():
        gui.session_state["package_json"] = None
        return
    try:
        gui.session_state["package_json"] = json.loads(json_str)
    except json.JSONDecodeError:
        gui.error("Invalid JSON")
