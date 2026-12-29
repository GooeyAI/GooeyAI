import json
import typing

import gooey_gui as gui
from fastapi import Depends
from fastapi import Form
from fastapi import HTTPException
from fastapi import Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from furl import furl
from pydantic import BaseModel, Field
from pydantic import ValidationError
from pydantic import create_model
from starlette.datastructures import FormData
from starlette.datastructures import UploadFile
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.status import (
    HTTP_402_PAYMENT_REQUIRED,
    HTTP_429_TOO_MANY_REQUESTS,
    HTTP_500_INTERNAL_SERVER_ERROR,
    HTTP_400_BAD_REQUEST,
)

from api_keys.models import ApiKey
from app_users.models import AppUser
from auth.token_authentication import api_auth_header
from bots.models import RetentionPolicy, SavedRun, SavedRunDeleted, Workflow
from daras_ai.image_input import upload_file_from_bytes
from daras_ai_v2 import settings
from daras_ai_v2.all_pages import all_api_pages
from daras_ai_v2.base import (
    BasePage,
    RecipeRunState,
)
from daras_ai_v2.fastapi_tricks import fastapi_request_form
from functions.models import CalledFunctionResponse
from recipes.BulkRunner import is_arr
from routers.custom_api_router import CustomAPIRouter
from workspaces.models import Workspace
from workspaces.widgets import set_current_workspace

if typing.TYPE_CHECKING:
    from functions.models import CalledFunction
    import celery.result

app = CustomAPIRouter()


O = typing.TypeVar("O")


## v2


class ApiResponseModelV2(BaseModel, typing.Generic[O]):
    id: str = Field(description="Unique ID for this run")
    url: str = Field(description="Web URL for this run")
    created_at: str = Field(description="Time when the run was created as ISO format")

    output: O = Field(description="Output of the run")


class FailedResponseDetail(BaseModel):
    id: str | None = Field(None, description="Unique ID for this run")
    url: str | None = Field(None, description="Web URL for this run")
    created_at: str | None = Field(
        None, description="Time when the run was created as ISO format"
    )

    error: str | None = Field(None, description="Error message if the run failed")


class FailedReponseModelV2(BaseModel):
    detail: FailedResponseDetail


class GenericErrorResponseDetail(BaseModel):
    error: str


class GenericErrorResponse(BaseModel):
    detail: GenericErrorResponseDetail


## v3


class BaseResponseModelV3(BaseModel):
    run_id: str = Field(description="Unique ID for this run")
    web_url: str = Field(description="Web URL for this run")
    created_at: str = Field(description="Time when the run was created as ISO format")


class AsyncApiResponseModelV3(BaseResponseModelV3):
    status_url: str = Field(
        description="URL to check the status of the run. Also included in the `Location` header of the response."
    )


class AsyncStatusResponseModelV3(BaseResponseModelV3, typing.Generic[O]):
    run_time_sec: float = Field(description="Total run time in seconds")
    status: RecipeRunState = Field(description="Status of the run")
    detail: str = Field(
        description="Details about the status of the run as a human readable string"
    )
    output: O | None = Field(
        None, description='Output of the run. Only available if status is `"completed"`'
    )


class RunSettings(BaseModel):
    retention_policy: typing.Literal[tuple(RetentionPolicy.names)] = Field(
        default=RetentionPolicy.keep.name,
        description=(
            "Policy for retaining the run data. "
            "`delete` (zero data retention) is only available to paid workspaces."
        ),
    )


def script_to_api(page_cls: typing.Type[BasePage]):
    # add the common settings to the request model
    request_model = create_model(
        page_cls.__name__ + "Request",
        __base__=page_cls.RequestModel,
        settings=(RunSettings, RunSettings()),
    )
    # encapsulate the response model with the ApiResponseModel
    response_output_model = create_model(
        page_cls.__name__ + "Output",
        __base__=page_cls.ResponseModel,
        called_functions=(list[CalledFunctionResponse], None),
    )

    v2_response_model = create_model(
        page_cls.__name__ + "Response",
        __base__=ApiResponseModelV2[response_output_model],
    )

    v3_async_response_model = AsyncApiResponseModelV3
    v3_status_response_model = create_model(
        page_cls.__name__ + "StatusResponse",
        __base__=AsyncStatusResponseModelV3[response_output_model],
    )

    common_errs = {
        HTTP_402_PAYMENT_REQUIRED: {"model": GenericErrorResponse},
        HTTP_429_TOO_MANY_REQUESTS: {"model": GenericErrorResponse},
    }

    for slug in page_cls.slug_versions:
        is_latest = slug == page_cls.canonical_slug()

        @app.post(
            f"/v2/{slug}",
            response_model=v2_response_model,
            responses={
                HTTP_500_INTERNAL_SERVER_ERROR: {"model": FailedReponseModelV2},
                **common_errs,
            },
            operation_id=slug,
            tags=[page_cls.title],
            name=page_cls.title + " (v2 sync)",
            include_in_schema=is_latest,
        )
        def run_api_json(
            request: Request,
            page_request: request_model,
            api_key: ApiKey = Depends(api_auth_header),
        ):
            result, sr = submit_api_call(
                page_cls=page_cls,
                query_params=dict(request.query_params),
                retention_policy=RetentionPolicy[
                    page_request.settings.retention_policy
                ],
                current_user=api_key.created_by,
                workspace=api_key.workspace,
                request_body=page_request.model_dump(exclude_unset=True),
                enable_rate_limits=True,
            )
            return build_sync_api_response(result, sr)

        @app.post(
            f"/v2/{slug}/form",
            response_model=v2_response_model,
            responses={
                HTTP_500_INTERNAL_SERVER_ERROR: {"model": FailedReponseModelV2},
                HTTP_400_BAD_REQUEST: {"model": GenericErrorResponse},
                **common_errs,
            },
            include_in_schema=False,
        )
        def run_api_form(
            request: Request,
            api_key: ApiKey = Depends(api_auth_header),
            form_data=fastapi_request_form,
            page_request_json: str = Form(alias="json"),
        ):
            # parse form data
            page_request = _parse_form_data(
                request_model,
                form_data,
                page_request_json,
                workspace=api_key.workspace,
                user=api_key.created_by,
            )
            # call regular json api
            return run_api_json(request, page_request=page_request, api_key=api_key)

        @app.post(
            f"/v3/{slug}/async",
            response_model=v3_async_response_model,
            responses=common_errs,
            operation_id="async__" + slug,
            name=page_cls.title + " (v3 async)",
            tags=[page_cls.title],
            status_code=202,
            include_in_schema=is_latest,
        )
        def run_api_json_async(
            request: Request,
            response: Response,
            page_request: request_model,
            api_key: ApiKey = Depends(api_auth_header),
        ):
            result, sr = submit_api_call(
                page_cls=page_cls,
                query_params=dict(request.query_params),
                retention_policy=RetentionPolicy[
                    page_request.settings.retention_policy
                ],
                current_user=api_key.created_by,
                workspace=api_key.workspace,
                request_body=page_request.model_dump(exclude_unset=True),
                enable_rate_limits=True,
            )
            ret = build_async_api_response(sr)
            response.headers["Location"] = ret["status_url"]
            response.headers["Access-Control-Expose-Headers"] = "Location"
            return ret

        @app.post(
            f"/v3/{slug}/async/form",
            response_model=v3_async_response_model,
            responses={
                HTTP_400_BAD_REQUEST: {"model": GenericErrorResponse},
                **common_errs,
            },
            include_in_schema=False,
        )
        def run_api_form_async(
            request: Request,
            response: Response,
            api_key: ApiKey = Depends(api_auth_header),
            form_data=fastapi_request_form,
            page_request_json: str = Form(alias="json"),
        ):
            # parse form data
            page_request = _parse_form_data(
                request_model,
                form_data,
                page_request_json,
                workspace=api_key.workspace,
                user=api_key.created_by,
            )
            # call regular json api
            return run_api_json_async(
                request, response=response, page_request=page_request, api_key=api_key
            )

        @app.get(
            f"/v3/{slug}/status",
            response_model=v3_status_response_model,
            responses=common_errs,
            operation_id="status__" + slug,
            tags=[page_cls.title],
            name=page_cls.title + " (v3 status)",
            include_in_schema=is_latest,
        )
        def get_run_status(
            run_id: str,
            api_key: ApiKey = Depends(api_auth_header),
        ):
            user = api_key.created_by
            # init a new page for every request
            self = page_cls(user=user, query_params=dict(run_id=run_id, uid=user.uid))
            sr = self.current_sr
            web_url = str(furl(self.app_url(run_id=run_id, uid=user.uid)))
            ret = {
                "run_id": run_id,
                "web_url": web_url,
                "created_at": sr.created_at.isoformat(),
                "run_time_sec": sr.run_time.total_seconds(),
            }
            if sr.error_code:
                return JSONResponse(
                    dict(detail=ret | dict(error=sr.error_msg)),
                    status_code=sr.error_code,
                )
            elif sr.error_msg:
                ret |= {"status": "failed", "detail": sr.error_msg}
            else:
                status = self.get_run_state(sr.to_dict())
                ret |= {"detail": sr.run_status or "", "status": status}
                if status == RecipeRunState.completed and sr.state:
                    ret |= {"output": sr.api_output()}
                    if sr.retention_policy == RetentionPolicy.delete:
                        sr.state = {}
                        sr.save(update_fields=["state", "updated_at"])
                return ret


def _parse_form_data(
    request_model: typing.Type[BaseModel],
    form_data: FormData,
    page_request_json: str,
    *,
    workspace: Workspace | None,
    user: AppUser | None,
):
    # load the json data
    try:
        page_request_data = json.loads(page_request_json)
    except json.JSONDecodeError as e:
        raise RequestValidationError(
            [{"type": "json_invalid", "loc": ["body", e.pos], "msg": str(e)}],
            body=e.doc,
        ) from e
    # fill in the file urls from the form data
    for key in form_data.keys():
        uf_list = form_data.getlist(key)
        if not (uf_list and isinstance(uf_list[0], UploadFile)):
            continue
        urls = [
            upload_file_from_bytes(
                uf.filename,
                uf.file.read(),
                uf.content_type,
                workspace=workspace,
                user=user,
                is_user_uploaded=True,
            )
            for uf in uf_list
        ]
        try:
            field_schema = request_model.model_json_schema()["properties"][key]
            field_is_arr = is_arr(field_schema)
        except KeyError:
            raise HTTPException(
                status_code=HTTP_400_BAD_REQUEST,
                detail=dict(error=f'Inavlid file field "{key}"'),
            )
        if field_is_arr:
            page_request_data.setdefault(key, []).extend(urls)
        else:
            page_request_data[key] = urls[0]
    # validate the request
    try:
        page_request = request_model.model_validate(page_request_data)
    except ValidationError as e:
        raise RequestValidationError(e.errors(), body=page_request_data) from e
    return page_request


def submit_api_call(
    *,
    page_cls: typing.Type[BasePage],
    query_params: dict,
    retention_policy: RetentionPolicy = None,
    current_user: AppUser,
    workspace: Workspace,
    request_body: dict,
    enable_rate_limits: bool = False,
    deduct_credits: bool = True,
    called_fn: typing.Optional["CalledFunction"] = None,
    surface: SavedRun.Surface = SavedRun.Surface.api,
    **defaults,
) -> tuple["celery.result.AsyncResult", SavedRun]:
    # the chat can be deleted while it works. Don't pass its text on to a new run
    if (
        called_fn
        and SavedRun.objects.filter(id=called_fn.saved_run_id, is_deleted=True).exists()
    ):
        raise SavedRunDeleted()
    page, sr = create_new_run(
        page_cls=page_cls,
        query_params=query_params,
        retention_policy=retention_policy,
        current_user=current_user,
        workspace=workspace,
        request_body=request_body,
        enable_rate_limits=enable_rate_limits,
        surface=surface,
        **defaults,
    )
    if called_fn:
        called_fn.function_run = sr
        called_fn.save()
    # submit the task
    result = page.call_runner_task(sr, deduct_credits=deduct_credits)
    return result, sr


def create_new_run(
    *,
    page_cls: typing.Type[BasePage],
    query_params: dict,
    retention_policy: RetentionPolicy = None,
    current_user: AppUser,
    workspace: Workspace,
    request_body: dict,
    enable_rate_limits: bool = False,
    surface: SavedRun.Surface = SavedRun.Surface.api,
    **defaults,
) -> tuple["BasePage", SavedRun]:
    ensure_retention_policy_allowed(retention_policy, workspace)

    # init a new page for every request
    query_params.setdefault("uid", current_user.uid)
    page = page_cls(user=current_user, query_params=query_params)
    set_current_workspace(page.request.session, workspace.id)

    # get saved state from db
    state = page.current_sr_to_session_state()
    state["variables"] = state.get("variables") or {}

    # merge variables: request overwrites, preserve existing; handle missing/null safely
    request_vars = request_body.pop("variables", None)
    if request_vars:
        state["variables"].update(request_vars)

    # merge request data
    state.update(request_body)

    # set streamlit session state
    gui.set_session_state(state)

    # create a new run
    try:
        sr = page.create_new_run(
            enable_rate_limits=enable_rate_limits,
            retention_policy=retention_policy or RetentionPolicy.keep,
            surface=surface,
            **defaults,
        )
    except ValidationError as e:
        raise RequestValidationError(e.errors(), body=gui.session_state) from e

    return page, sr


NO_RETAIN_PAYMENT_REQUIRED_MESSAGE = (
    "The `delete` retention policy (zero data retention) is only available to paid workspaces. "
    "Please buy credits or upgrade your plan at {billing_url} to use it."
)


def ensure_retention_policy_allowed(
    retention_policy: RetentionPolicy | None, workspace: Workspace
):
    if retention_policy != RetentionPolicy.delete or workspace.is_paying:
        return
    billing_url = str(furl(settings.APP_BASE_URL) / "account" / "billing" / "")
    raise HTTPException(
        status_code=HTTP_402_PAYMENT_REQUIRED,
        detail=dict(
            error=NO_RETAIN_PAYMENT_REQUIRED_MESSAGE.format(billing_url=billing_url)
        ),
    )


def build_async_api_response(sr: "SavedRun") -> dict:
    web_url = sr.get_app_url()
    status_url = str(
        furl(settings.API_BASE_URL, query_params=dict(run_id=sr.run_id))
        / "v3"
        / Workflow(sr.workflow).page_cls.canonical_slug()
        / "status/"
    )
    return dict(
        run_id=sr.run_id,
        web_url=web_url,
        created_at=sr.created_at.isoformat(),
        status_url=status_url,
    )


def build_sync_api_response(
    result: "celery.result.AsyncResult", sr: "SavedRun"
) -> JSONResponse:
    web_url = sr.get_app_url()
    # wait for the result
    sr.wait_for_celery_result(result)
    if sr.retention_policy == RetentionPolicy.delete:
        sr.state = {}
        sr.save(update_fields=["state", "updated_at"])
    # check for errors
    if sr.error_msg:
        return JSONResponse(
            dict(
                detail=dict(
                    id=sr.run_id,
                    url=web_url,
                    created_at=sr.created_at.isoformat(),
                    error=sr.error_msg,
                )
            ),
            status_code=sr.error_code or HTTP_500_INTERNAL_SERVER_ERROR,
        )
    else:
        # return updated state
        return JSONResponse(
            jsonable_encoder(
                dict(
                    id=sr.run_id,
                    url=web_url,
                    created_at=sr.created_at.isoformat(),
                    output=sr.api_output(),
                ),
            ),
        )


def setup_pages():
    for page_cls in all_api_pages:
        script_to_api(page_cls)


setup_pages()


class BalanceResponse(BaseModel):
    balance: int = Field(description="Current balance in credits")


@app.get("/v1/balance/", response_model=BalanceResponse, tags=["Misc"])
def get_balance(api_key: ApiKey = Depends(api_auth_header)):
    return BalanceResponse(balance=api_key.workspace.balance)


@app.get("/status")
async def health():
    return "OK"
