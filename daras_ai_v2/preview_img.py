import mimetypes
import os
import typing

from furl import furl


PreviewSizes = typing.Literal[
    "400x400", "1170x1560", "40x40", "72x72", "80x80", "96x96"
]


def media_preview_img(
    file_url: str | None, size: PreviewSizes = "400x400"
) -> str | None:
    from daras_ai_v2.doc_search_settings_widgets import is_user_uploaded_url

    if not (file_url and is_user_uploaded_url(file_url)):
        return None

    f = furl(file_url.strip("/"))
    segments = f.path.segments
    if not segments:
        return None
    preview_name = _preview_name(segments[-1], size)
    if not preview_name:
        return None
    f.path.segments = segments[:-1] + ["thumbs", preview_name]
    return str(f)


def list_preview_object_names(object_name: str) -> set[str]:
    """Every preview that the bucket may hold for an object."""
    dirname, basename = os.path.split(object_name)
    return {
        os.path.join(dirname, "thumbs", preview_name)
        for size in typing.get_args(PreviewSizes)
        if (preview_name := _preview_name(basename, size))
    }


def _preview_name(basename: str, size: PreviewSizes) -> str | None:
    base, ext = os.path.splitext(basename)
    content_type = mimetypes.guess_type(basename)[0] or ""
    if content_type.startswith("video/"):
        return f"{base}.gif"
    if content_type in {"image/png", "image/jpeg", "image/tiff", "image/webp"}:
        return f"{base}_{size}{ext}"
    return None
