import datetime
import math
import mimetypes
import os
import re
import typing
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote

import numpy as np
import requests
from django.db import transaction
from furl import furl
from PIL import Image, ImageOps

from daras_ai_v2 import gcs_v2, settings
from daras_ai_v2.exceptions import UserError
from files.models import FileMetadata, UploadedFile

if typing.TYPE_CHECKING:
    from google.cloud.storage import Blob, Bucket

    from app_users.models import AppUser
    from workspaces.models import Workspace


def resize_img_pad(img_bytes: bytes, size: tuple[int, int]) -> bytes:
    img_cv2 = bytes_to_cv2_img(img_bytes)
    img_pil = Image.fromarray(img_cv2)
    img_pil = ImageOps.pad(img_pil, size)
    img_cv2 = np.array(img_pil)
    return cv2_img_to_bytes(img_cv2)


def resize_img_scale(img_bytes: bytes, size: tuple[int, int]) -> bytes:
    img_cv2 = bytes_to_cv2_img(img_bytes)
    img_pil = Image.fromarray(img_cv2)
    downscale_factor = get_downscale_factor(im_size=img_pil.size, max_size=size)
    if downscale_factor:
        img_pil = ImageOps.scale(img_pil, downscale_factor)
    img_cv2 = np.array(img_pil)
    return cv2_img_to_bytes(img_cv2)


def get_downscale_factor(
    *, im_size: tuple[int, int], max_size: tuple[int, int]
) -> float | None:
    downscale_factor = math.sqrt(
        (max_size[0] * max_size[1]) / (im_size[0] * im_size[1])
    )
    if downscale_factor < 0.99:
        return downscale_factor
    else:
        return None


def resize_img_fit(img_bytes: bytes, size: tuple[int, int]) -> bytes:
    img_cv2 = bytes_to_cv2_img(img_bytes)
    img_pil = Image.fromarray(img_cv2)
    img_pil = ImageOps.fit(img_pil, size)
    img_cv2 = np.array(img_pil)
    return cv2_img_to_bytes(img_cv2)


def delete_uploaded_url(url: str):
    from daras_ai_v2.doc_search_settings_widgets import is_user_uploaded_url

    if not is_user_uploaded_url(url):
        return
    if settings.GCS_PUBLIC_BUCKET_NAME:
        blob = gcs_bucket().blob(
            url.split(settings.GCS_PUBLIC_BUCKET_NAME)[-1].strip("/")
        )
        UploadedFile.objects.from_gcs_blob(blob).delete()
    else:
        try:
            relpath = Path(furl(url).pathstr).relative_to(settings.MEDIA_URL)
        except ValueError:
            return
        abspath = settings.MEDIA_ROOT / relpath
        abspath.unlink(missing_ok=True)


@contextmanager
def temp_upload_file_from_bytes(
    filename: str,
    data: bytes,
    content_type: str | None = None,
    *,
    workspace: typing.Optional["Workspace"] = None,
    user: typing.Optional["AppUser"] = None,
    is_user_uploaded: bool = False,
) -> typing.Iterator[str]:
    if settings.GCS_PUBLIC_BUCKET_NAME:
        blob = gcs_blob_for(filename)
        uploaded_file, public_url = upload_gcs_blob_from_bytes(
            blob,
            data,
            content_type,
            filename=filename,
            workspace=workspace,
            user=user,
            is_user_uploaded=is_user_uploaded,
        )
        try:
            yield public_url
        finally:
            uploaded_file.delete()
    else:
        path, public_url = save_local_file_from_bytes(filename, data)
        try:
            yield public_url
        finally:
            path.unlink(missing_ok=True)


def upload_file_from_bytes(
    filename: str,
    data: bytes,
    content_type: str | None = None,
    *,
    workspace: typing.Optional["Workspace"] = None,
    user: typing.Optional["AppUser"] = None,
    is_user_uploaded: bool = False,
) -> str:
    if settings.GCS_PUBLIC_BUCKET_NAME:
        blob = gcs_blob_for(filename)
        return upload_gcs_blob_from_bytes(
            blob,
            data,
            content_type,
            filename=filename,
            workspace=workspace,
            user=user,
            is_user_uploaded=is_user_uploaded,
        )[1]
    else:
        return save_local_file_from_bytes(filename, data)[1]


@contextmanager
def generate_signed_url(filename: str, content_type: str | None = None):
    blob = gcs_blob_for(filename)
    content_type: str = (
        content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"
    )
    upload_url = blob.generate_signed_url(
        version="v4",
        expiration=datetime.timedelta(hours=12),
        method="PUT",
        content_type=content_type,
    )
    with register_blob(blob, filename=filename, content_type=content_type):
        yield upload_url, blob.public_url


def gcs_blob_for(filename: str) -> "Blob":
    filename = safe_filename(filename)
    bucket = gcs_bucket()
    blob = bucket.blob(
        os.path.join(settings.GCS_PUBLIC_MEDIA_PATH, str(uuid.uuid1()), filename)
    )
    return blob


def upload_gcs_blob_from_bytes(
    blob: "Blob",
    data: bytes,
    content_type: str | None = None,
    *,
    filename: str | None = None,
    workspace: typing.Optional["Workspace"] = None,
    user: typing.Optional["AppUser"] = None,
    is_user_uploaded: bool = False,
) -> typing.Tuple[UploadedFile, str]:
    if not content_type:
        content_type = mimetypes.guess_type(blob.path)[0]
    content_type = content_type or "application/octet-stream"
    with register_blob(
        blob,
        filename=filename,
        content_type=content_type,
        total_bytes=len(data),
        workspace=workspace,
        user=user,
        is_user_uploaded=is_user_uploaded,
    ) as uploaded_file:
        blob.upload_from_string(data, content_type=content_type)
    return uploaded_file, blob.public_url


def save_local_file_from_bytes(filename: str, data: bytes) -> tuple[Path, str]:
    path = settings.MEDIA_ROOT / str(uuid.uuid1()) / safe_filename(filename)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    url = str(
        furl(settings.APP_BASE_URL)
        / settings.MEDIA_URL
        / str(path.relative_to(settings.MEDIA_ROOT))
    )
    return path, url


@contextmanager
def register_blob(
    blob: "Blob",
    *,
    filename: str | None = None,
    content_type: str | None = None,
    total_bytes: int | None = None,
    workspace: typing.Optional["Workspace"] = None,
    user: typing.Optional["AppUser"] = None,
    is_user_uploaded: bool = False,
) -> typing.Iterator[UploadedFile]:
    from google.api_core import exceptions as gcs_exceptions

    from app_users.models import AppUser
    from celeryapp.tasks import get_running_saved_run

    saved_run = get_running_saved_run()
    if saved_run:
        if workspace is None:
            workspace = saved_run.workspace
        if user is None and saved_run.uid:
            user = AppUser.objects.filter(uid=saved_run.uid).first()

    if content_type is None:
        content_type = (
            blob.content_type
            or mimetypes.guess_type(blob.name)[0]
            or "application/octet-stream"
        )

    if total_bytes is None:
        total_bytes = blob.size or 0

    with transaction.atomic():
        metadata = FileMetadata.objects.create(
            name=truncate_filename(filename or Path(blob.name).name, maxlen=255),
            etag=blob.etag,
            mime_type=content_type,
            total_bytes=total_bytes,
        )
        uploaded_file, created = UploadedFile.objects.get_or_create(
            bucket_name=blob.bucket.name,
            object_name=blob.name,
            defaults=dict(
                metadata=metadata,
                f_url=blob.public_url,
                saved_run=saved_run,
                workspace=workspace,
                user=user,
                is_user_uploaded=is_user_uploaded,
                is_uploading=True,
            ),
        )

    try:
        yield uploaded_file
    except Exception:
        if created:
            uploaded_file.delete()
        raise

    # Reload once so presigned-URL uploads commit the real etag/size/mime_type.
    # In-process uploads already have these on the blob from upload_from_string.
    if not blob.etag:
        try:
            blob.reload()
        except gcs_exceptions.NotFound:
            if created:
                uploaded_file.delete()
            return

    FileMetadata.objects.filter(pk=uploaded_file.metadata_id).update(
        etag=blob.etag,
        mime_type=blob.content_type or content_type,
        total_bytes=blob.size or 0,
    )
    UploadedFile.objects.filter(pk=uploaded_file.pk).update(is_uploading=False)


def gcs_bucket() -> "Bucket":
    if not settings.GCS_PUBLIC_BUCKET_NAME:
        raise UserError("This feature is only available with GCS")

    from firebase_admin import storage

    return storage.bucket(settings.GCS_PUBLIC_BUCKET_NAME)


def cv2_img_to_bytes(img: np.ndarray) -> bytes:
    import cv2

    return cv2.imencode(".png", img)[1].tobytes()


def bytes_to_cv2_img(img_bytes: bytes, greyscale=False) -> np.ndarray:
    import cv2

    if greyscale:
        flags = cv2.IMREAD_GRAYSCALE
    else:
        flags = cv2.IMREAD_COLOR
    img_cv2 = cv2.imdecode(np.frombuffer(img_bytes, dtype=np.uint8), flags=flags)
    if not img_exists(img_cv2):
        raise UserError("Bad Image")
    return img_cv2


def img_exists(img: np.ndarray | str) -> bool:
    if isinstance(img, np.ndarray):
        return bool(len(img))
    else:
        return bool(img)


FILENAME_WHITELIST = re.compile(r"[ a-zA-Z0-9\-_.]")


def safe_filename(filename: str) -> str:
    matches = FILENAME_WHITELIST.finditer(filename)
    filename = "".join(match.group(0) for match in matches)
    # collapse the spaces left behind by stripped characters, e.g. emoji in model labels
    filename = " ".join(filename.split())
    p = Path(filename)
    out = truncate_filename(p.stem) + p.suffix
    return out


def truncate_filename(
    text: str | bytes, maxlen: int = 100, sep: str | bytes = "..."
) -> str | bytes:
    if len(text) <= maxlen:
        return text
    assert len(sep) <= maxlen
    mid = (maxlen - len(sep)) // 2
    return text[:mid] + sep + text[-mid:]


def truncate_text_words(text: str, maxlen: int, sep: str = " …") -> str:
    if len(text) <= maxlen:
        return text
    assert len(sep) <= maxlen
    match = re.match(r"^(.{0,%d}\S)(\s)" % (maxlen - len(sep) - 1), text, flags=re.S)
    if match:
        trunc = match.group(1)
    else:
        trunc = text[: maxlen - len(sep)]
    return trunc + sep


# Add some missing mimetypes
mimetypes.add_type("audio/wav", ".wav")


def guess_ext_from_response(response: requests.Response) -> str:
    mimetype = get_mimetype_from_response(response)
    return mimetypes.guess_extension(mimetype) or ""


def get_mimetype_from_response(response: requests.Response) -> str:
    content_type = response.headers.get("Content-Type", "")
    content_type = content_type.split(";")[0]
    if content_type in gcs_v2.dumb_content_types:
        content_type = ""
    return content_type


def gcs_public_url_to_uri(url: str) -> str:
    """
    The gs:// uri of a file uploaded to our bucket, refusing any other url.

    Google APIs read gs:// uris with our own service account, so a uri built from any
    other url could name a bucket or object the caller has no business reading.
    """
    path = _get_gcs_public_media_path(url)
    if not path:
        raise UserError(
            f"{url} isn't a file uploaded to Gooey, so it can't be passed to Google "
            "directly."
        )
    return "gs:/" + path


def is_gcs_public_media_url(url: str) -> bool:
    """Whether this is a file uploaded to our bucket's media folder."""
    return bool(_get_gcs_public_media_path(url))


def _get_gcs_public_media_path(url: str) -> str | None:
    """
    The /bucket/path/to/file of a file uploaded to our bucket's media folder, or None
    for any other url.

    Parsed rather than matched as a substring (like is_user_uploaded_url), so a url
    can't pass by containing the prefix in its query string. Percent-encoding is
    resolved before checking, and a path with dot or empty segments is refused: it
    could climb out of the folder, and GCS object names are literal, so tidying it up
    would name a different object.
    """
    if not settings.GCS_PUBLIC_BUCKET_NAME:
        return None
    f = furl(url)
    if f.origin != gcs_v2.GCS_BASE_URL:
        return None
    # strip the slashes, because join() drops everything before an absolute part
    media_dir = os.path.join(
        "/",
        settings.GCS_PUBLIC_BUCKET_NAME.strip("/"),
        settings.GCS_PUBLIC_MEDIA_PATH.strip("/"),
        "",
    )
    path = unquote(f.pathstr)
    if path != os.path.normpath(path):
        return None
    if not path.startswith(media_dir):
        return None
    return path
