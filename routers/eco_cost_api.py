import fastapi
import gooey_gui as gui
from app_users.models import AppUser
from bots.models import PublishedRun, RetentionPolicy, SavedRun, Workflow
from routers.custom_api_router import CustomAPIRouter
from starlette.requests import Request
from widgets.bulk_eco_cost import eco_cost_rows, render_bulk_eco_costs

router = CustomAPIRouter()


@router.post("/__/eco-costs/")
def eco_costs(
    request: Request,
    run_id: str = fastapi.Body(embed=True),
    uid: str = fastapi.Body(embed=True),
):
    """
    The eco cost of a run, worked out on each request. A bulk run has one entry for
    each workflow run it started, and comes with its rendered summary.
    """
    sr = SavedRun.objects.filter(run_id=run_id, uid=uid).first()
    if not sr or not can_view_eco_costs(request.user, sr):
        raise fastapi.HTTPException(status_code=404)
    rows = eco_cost_rows(sr)

    def render():
        if sr.workflow == Workflow.BULK_RUNNER:
            render_bulk_eco_costs(rows)
        return dict(eco_costs=rows)

    return gui.renderer(render)


def can_view_eco_costs(user: AppUser | None, sr: SavedRun) -> bool:
    """The same rules as opening the run's own page."""
    if sr.retention_policy == RetentionPolicy.delete:
        return False
    if AppUser.objects.filter(uid=sr.uid, is_disabled=True).exists():
        return False
    page_cls = Workflow(sr.workflow).page_cls
    _, pr = page_cls.get_sr_pr_from_query_params("", sr.run_id, sr.uid)
    # a private run can also be opened from a public workflow that was saved from it
    prs = [pr, *PublishedRun.objects.filter(saved_run=sr)]
    return any(page_cls.is_user_authorized_for_run(user, sr, pr) for pr in prs)
