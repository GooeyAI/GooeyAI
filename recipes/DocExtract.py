import json
import threading
import typing

import requests
from aifail import retry_if
from django.db.models import IntegerChoices
from furl import furl
from pydantic import BaseModel, Field

import gooey_gui as gui
from ai_models.llm_openapi import LLMMarker
from bots.models import Workflow
from daras_ai.image_input import upload_file_from_bytes
from daras_ai_v2 import settings
from daras_ai_v2.azure_doc_extract import (
    azure_document_intelligence_models,
    run_azure_doc_extract_on_page,
)
from daras_ai_v2.base import BasePage
from daras_ai_v2.doc_search_settings_widgets import (
    bulk_documents_uploader,
    is_user_uploaded_url,
)
from daras_ai_v2.exceptions import raise_for_status
from daras_ai_v2.field_render import field_desc, field_title
from daras_ai_v2.functional import (
    apply_parallel,
    flatapply_parallel,
)
from daras_ai_v2.gdrive_downloader import gdrive_download, is_gdrive_url
from daras_ai_v2.language_model import (
    run_language_model,
)
from daras_ai_v2.language_model_settings_widgets import (
    LanguageModelSettings,
    language_model_selector,
    language_model_settings,
)
from daras_ai_v2.loom_video_widget import youtube_video
from daras_ai_v2.mistral_ocr import run_mistral_ocr_on_page
from daras_ai_v2.pydantic_validation import HttpUrlStr, OptionalHttpUrlStr
from daras_ai_v2.scraping_proxy import requests_scraping_kwargs
from daras_ai_v2.settings import service_account_key_path
from daras_ai_v2.speech.asr import AsrModels, run_asr
from daras_ai_v2.speech.audio import audio_url_to_wav_url
from daras_ai_v2.speech.translation import TranslationModels, run_translate
from daras_ai_v2.vector_search import (
    add_page_number_to_pdf,
    doc_or_yt_url_to_file_metas,
    doc_url_to_file_metadata,
    doc_url_to_text_pages,
    get_pdf_num_pages,
    is_yt_dlp_able_url,
    yt_dlp_extract_info,
    yt_dlp_info_to_entries,
)
from files.models import FileMetadata
from recipes.asr_page import AsrPage
from recipes.DocSearch import render_documents
from recipes.Translation import TranslationOptions


class Columns(IntegerChoices):
    webpage_url = 1, "url"
    title = 2, "title"
    final_output = 3, "snippet/sections"
    description = 4, "Description"
    content_url = 5, "Content URL"
    transcript = 6, "Transcript"
    translation = 7, "Translation"
    summary = 8, "Summarized"
    status = 9, "Status"


class DocExtractPage(BasePage):
    title = "Synthetic Data Maker for Videos & PDFs"
    explore_image = "https://storage.googleapis.com/dara-c1b52.appspot.com/daras_ai/media/aeb83ee8-889e-11ee-93dc-02420a000143/Youtube%20transcripts%20GPT%20extractions.png.png"
    workflow = Workflow.DOC_EXTRACT
    slug_versions = ["youtube-bot", "doc-extract"]
    price = 500

    class RequestModelBase(BasePage.RequestModel):
        documents: list[HttpUrlStr]

        sheet_url: OptionalHttpUrlStr = None

        selected_model: LLMMarker | None = None
        document_model: str | None = Field(
            "azure-prebuilt-layout",
            title="🩻 Document Intelligence Model",
            description="Select a model to extract text from photos and documents.",
        )
        selected_asr_model: typing.Literal[tuple(e.name for e in AsrModels)] | None = (
            None
        )
        language: str | None = None

        translation_model: (
            typing.Literal[tuple(e.name for e in TranslationModels)] | None
        ) = None

        google_translate_target: str | None = Field(
            None,
            deprecated=True,
            description="use `translation_model` & `translation_target` instead.",
        )

        task_instructions: str | None = None

    class RequestModel(LanguageModelSettings, TranslationOptions, RequestModelBase):
        pass

    class ResponseModel(BaseModel):
        output_documents: list[HttpUrlStr] | None = None

    def current_sr_to_session_state(self) -> dict:
        state = super().current_sr_to_session_state()
        google_translate_target = state.pop("google_translate_target", None)
        translation_model = state.get("translation_model")
        if google_translate_target and not translation_model:
            state["translation_model"] = TranslationModels.google.name
            state["translation_target"] = google_translate_target
        return state

    @classmethod
    def get_example_preferred_fields(cls, state: dict) -> list[str]:
        return [
            "selected_model",
            "document_model",
            "language",
            "translation_model",
            "translation_target",
        ]

    def render_form_v2(self):
        bulk_documents_uploader(
            "##### 🤖 Youtube/PDF/Drive/Web URLs",
        )
        document_intelligence_settings(
            title="##### " + field_title(DocExtractPage.RequestModel, "document_model"),
            help=field_desc(DocExtractPage.RequestModel, "document_model"),
        )
        gui.text_input(
            "📊 Google Sheets URL _(optional)_",
            key="sheet_url",
        )

    def validate_form_v2(self):
        assert gui.session_state.get("documents"), "Please provide input documents"

    def render_run_preview_output(self, state: dict):
        if sheet_url := state.get("sheet_url"):
            render_documents(state, label="**Input Documents**")
            gui.write("**Google Sheets URL**")
            gui.write(sheet_url)
        else:
            render_documents(
                state, label="**Output Documents**", key="output_documents"
            )

    def render_usage_guide(self):
        youtube_video("p7ZLb-loR_4")

    def render_settings(self):
        gui.text_area(
            "##### 👩‍🏫 Task Instructions",
            key="task_instructions",
            height=300,
        )
        selected_model = language_model_selector()
        language_model_settings(selected_model)

        gui.write("---")

        gui.markdown("#### 🦻 Speech Recognition & Translation")
        gui.caption("Recognize speech and translate for audio and video files.")

        AsrPage.render_speech_and_translation_inputs(asr_model_key="selected_asr_model")
        AsrPage.render_translation_advanced_settings()

        gui.write("---")

    def related_workflows(self) -> list:
        from recipes.asr_page import AsrPage
        from recipes.CompareLLM import CompareLLMPage
        from recipes.DocSearch import DocSearchPage
        from recipes.VideoBots import VideoBotsPage

        return [VideoBotsPage, AsrPage, CompareLLMPage, DocSearchPage]

    def run_v2(
        self,
        request: "DocExtractPage.RequestModel",
        response: "DocExtractPage.ResponseModel",
    ):
        import gspread.utils

        if request.sheet_url:
            entries = yield from flatapply_parallel(
                extract_info,
                request.documents,
                message="Extracting metadata...",
                max_workers=50,
            )

            yield "Preparing sheet..."
            spreadsheet_id = gspread.utils.extract_id_from_url(request.sheet_url)
            ensure_header(spreadsheet_id)
            row_numbers = init_sheet(spreadsheet_id, entries)

            yield from apply_parallel(
                lambda entry, row: process_entry(
                    spreadsheet_id=spreadsheet_id,
                    entry=entry,
                    row=row,
                    request=request,
                ),
                entries,
                row_numbers,
                max_workers=4,
                message="Updating sheet...",
            )
        else:
            file_url_metas = yield from flatapply_parallel(
                lambda f_url: doc_or_yt_url_to_file_metas(f_url)[1],
                request.documents,
                message="Extracting metadata...",
            )
            file_urls, file_metas = zip(*file_url_metas)
            output_documents = yield from apply_parallel(
                lambda *args: _doc_extract_and_upload(request, *args),
                file_urls,
                file_metas,
                max_workers=4,
                message="Processing documents...",
            )
            response.output_documents = list(filter(None, output_documents))


def _doc_extract_and_upload(
    request: DocExtractPage.RequestModel, f_url: str, file_meta: FileMetadata
) -> str | None:
    import pandas as pd

    pages = doc_url_to_text_pages(
        f_url=f_url,
        file_meta=file_meta,
        selected_asr_model=request.selected_asr_model,
        document_model=request.document_model,
    )
    if isinstance(pages, pd.DataFrame):
        return upload_file_from_bytes(
            file_meta.name + ".csv",
            pages.to_csv(index=False).encode(),
            content_type="text/csv",
        )
    elif len(pages) <= 1:
        return upload_file_from_bytes(
            file_meta.name + ".txt",
            "".join(pages).encode(),
            content_type="text/plain",
        )
    else:
        return upload_file_from_bytes(
            file_meta.name + ".json",
            json.dumps(pages).encode(),
            content_type="application/json",
        )


def ensure_header(spreadsheet_id):
    get_spreadsheet_service().values().update(
        spreadsheetId=spreadsheet_id,
        range=f"A1:{col_i2a(len(Columns))}1",
        body={"values": [Columns.labels]},
        valueInputOption="RAW",
    ).execute()


def init_sheet(spreadsheet_id: str, entries: list[dict | None]) -> list[int | None]:
    import gspread.utils

    start_row = 2
    spreadsheets = get_spreadsheet_service()

    # find existing rows
    values = [
        row[0].strip() if row else ""
        for row in spreadsheets.values()
        .get(
            spreadsheetId=spreadsheet_id,
            range=f"{col_i2a(Columns.webpage_url.value)}{start_row}:{col_i2a(Columns.webpage_url.value)}",
        )
        .execute()
        .get("values", [[]])
    ]

    row_numbers = [None] * len(entries)
    to_append = []
    for i, entry in enumerate(entries):
        try:
            idx = values.index(entry["webpage_url"])
        except ValueError:
            row = [""] * len(Columns)
            row[Columns.webpage_url.value - 1] = entry["webpage_url"]
            to_append.append(row)
        else:
            row_numbers[i] = idx + start_row

    # append all missing rows
    response = (
        spreadsheets.values()
        .append(
            spreadsheetId=spreadsheet_id,
            range=f"A{start_row}:A",
            body={"values": to_append},
            valueInputOption="RAW",
            insertDataOption="INSERT_ROWS",
        )
        .execute()
    )
    updated_range = response["updates"]["updatedRange"].split("!")[1]
    start_idx = gspread.utils.a1_range_to_grid_range(updated_range)["startRowIndex"]
    for i, row in enumerate(row_numbers):
        if row is None:
            start_idx += 1
            row_numbers[i] = start_idx

    # update all rows with metadata
    spreadsheets.values().batchUpdate(
        spreadsheetId=spreadsheet_id,
        body={
            "valueInputOption": "RAW",
            "data": [
                {
                    "range": f"{col_i2a(col)}{row}:{col_i2a(col)}{row}",
                    "values": [[value]],
                }
                for row, entry in zip(row_numbers, entries)
                for col, value in [
                    (Columns.webpage_url.value, entry["webpage_url"]),
                    (Columns.title.value, entry.get("title", "")),
                    (Columns.description.value, entry.get("description", "")),
                    (Columns.status.value, "Pending"),
                ]
            ],
        },
    ).execute()

    return row_numbers


def col_i2a(col: int) -> str:
    div = col
    label = ""
    while div:
        (div, mod) = divmod(div, 26)
        if mod == 0:
            mod = 26
            div -= 1
        label = chr(mod + 64) + label
    return label


def extract_info(url: str) -> list[dict | None]:
    if is_yt_dlp_able_url(url):
        return yt_dlp_info_to_entries(yt_dlp_extract_info(url))

    # assume it's a direct link
    file_meta = doc_url_to_file_metadata(url)
    assert file_meta.mime_type, f"Could not determine mime type for {url}"

    if "application/pdf" in file_meta.mime_type:
        f = furl(url)
        if is_gdrive_url(f):
            f_bytes, _ = gdrive_download(f, file_meta.mime_type)
            content_url = upload_file_from_bytes(
                file_meta.name, f_bytes, content_type=file_meta.mime_type
            )
        else:
            if is_user_uploaded_url(url):
                r = requests.get(url)
            else:
                r = requests.get(
                    url,
                    timeout=settings.EXTERNAL_REQUEST_TIMEOUT_SEC,
                    **requests_scraping_kwargs(),
                )
            raise_for_status(r, is_user_url=True)
            f_bytes = r.content
            content_url = url
        num_pages = get_pdf_num_pages(f_bytes)
        return [
            {
                "webpage_url": add_page_number_to_pdf(f, page_num).url,
                "title": f"{file_meta.name}, page {page_num}",
                "doc_meta": file_meta,
                # "pdf_page": page,
                "content_url": add_page_number_to_pdf(content_url, page_num).url,
                "page_num": page_num,
            }
            for i in range(num_pages)
            if (page_num := i + 1)
        ]
    else:
        return [
            {
                "webpage_url": url,
                "title": file_meta.name,
                "doc_meta": file_meta,
            },
        ]


def process_entry(
    spreadsheet_id: str,
    row: int,
    entry: dict | None,
    request: DocExtractPage.RequestModel,
):
    if not (entry and entry.get("webpage_url")):
        return

    try:
        for status in process_source(
            request=request,
            spreadsheet_id=spreadsheet_id,
            row=row,
            entry=entry,
        ):
            update_cell(spreadsheet_id, row, Columns.status.value, status)
    except:
        update_cell(spreadsheet_id, row, Columns.status.value, "Error")
        raise
    else:
        update_cell(spreadsheet_id, row, Columns.status.value, "Done")


def process_source(
    *,
    request: DocExtractPage.RequestModel,
    spreadsheet_id: str,
    row: int,
    entry: dict,
) -> typing.Iterator[str | None]:
    webpage_url = entry["webpage_url"]
    doc_meta = entry.get("doc_meta")

    # get the values in existing row
    existing_values = (
        get_spreadsheet_service()
        .values()
        .get(spreadsheetId=spreadsheet_id, range=f"{row}:{row}")
        .execute()
        .get("values", [[]])[0]
    )
    # pad with None to avoid index errors
    existing_values = (
        [None] + existing_values + [None] * max(len(Columns) - len(existing_values), 0)
    )

    content_url = existing_values[Columns.content_url.value]
    is_yt = is_yt_dlp_able_url(webpage_url)
    is_pdf = doc_meta and "application/pdf" in doc_meta.mime_type
    is_video = doc_meta and (
        "video/" in doc_meta.mime_type or "audio/" in doc_meta.mime_type
    )
    if not content_url:
        yield "Downloading"
        if is_yt or is_video:
            content_url, _, _ = audio_url_to_wav_url(webpage_url)
        elif is_pdf:
            content_url = entry.get("content_url") or webpage_url
        else:
            raise NotImplementedError(
                f"Unsupported type {doc_meta and doc_meta.mime_type} for {webpage_url}"
            )
        update_cell(spreadsheet_id, row, Columns.content_url.value, content_url)

    transcript = existing_values[Columns.transcript.value]
    if not transcript:
        if is_yt or is_video:
            yield "Transcribing"
            transcript = run_asr(
                content_url, request.selected_asr_model, language=request.language
            )
        elif is_pdf:
            yield "Extracting PDF"
            model_id = request.document_model
            if model_id.startswith("mistral-"):
                model_id = "mistral-ocr-latest"
                extract_fn = run_mistral_ocr_on_page
            else:
                if model_id.startswith("azure-"):
                    model_id = model_id.removeprefix("azure-")
                extract_fn = run_azure_doc_extract_on_page
            transcript = extract_fn(
                content_url, entry.get("page_num"), model_id=model_id
            )
        else:
            raise NotImplementedError(
                f"Unsupported type {doc_meta and doc_meta.mime_type} for {webpage_url}"
            )
        update_cell(spreadsheet_id, row, Columns.transcript.value, transcript)

    if is_pdf:
        final_col_name = "sections"
    else:
        final_col_name = "snippet"
    final_value = transcript

    if request.translation_model:
        translation = existing_values[Columns.translation.value]
        if not translation:
            yield "Translating"
            translation = run_translate(
                texts=[transcript],
                target_language=request.translation_target,
                source_language=request.translation_source,
                model=request.translation_model,
                glossary_url=request.glossary_document,
            )[0]
            update_cell(spreadsheet_id, row, Columns.translation.value, translation)
        final_value = translation
    else:
        translation = transcript
        update_cell(spreadsheet_id, row, Columns.translation.value, "")

    summary = existing_values[Columns.summary.value]
    if request.task_instructions:
        if not summary:
            yield "Summarizing"
            prompt = request.task_instructions.strip() + "\n\n" + translation
            summary = "\n---\n".join(
                run_language_model(
                    model=request.selected_model,
                    quality=request.quality,
                    num_outputs=request.num_outputs,
                    temperature=request.sampling_temperature,
                    prompt=prompt,
                    max_tokens=request.max_tokens,
                    avoid_repetition=request.avoid_repetition,
                    response_format_type=request.response_format_type,
                    reasoning_effort=request.reasoning_effort,
                )
            )
            update_cell(spreadsheet_id, row, Columns.summary.value, summary)
        if final_col_name != "sections":
            final_value = f"content={final_value}\ncontent={summary}"
            final_col_name = "sections"
        else:
            final_value = f"{final_value}\ncontent={summary}"
    else:
        update_cell(spreadsheet_id, row, Columns.summary.value, "")

    update_cell(spreadsheet_id, 1, Columns.final_output.value, final_col_name)
    update_cell(spreadsheet_id, row, Columns.final_output.value, final_value)


def google_api_should_retry(e: Exception) -> bool:
    from googleapiclient.errors import HttpError

    return (
        isinstance(e, HttpError)
        and (e.resp.status in (408, 429) or e.resp.status > 500)
    ) or isinstance(e, TimeoutError)


@retry_if(google_api_should_retry)
def update_cell(spreadsheet_id: str, row: int, col: int, value: str):
    get_spreadsheet_service().values().update(
        spreadsheetId=spreadsheet_id,
        range=f"{col_i2a(col)}{row}:{col_i2a(col)}{row}",
        body={"values": [[value]]},
        valueInputOption="RAW",
    ).execute()


threadlocal = threading.local()


def get_spreadsheet_service():
    from googleapiclient.discovery import build
    from oauth2client.service_account import ServiceAccountCredentials

    try:
        return threadlocal.spreadsheets
    except AttributeError:
        # Authenticate with the Google Sheets API using a service account
        scope = [
            "https://www.googleapis.com/auth/drive",
        ]
        creds = ServiceAccountCredentials.from_json_keyfile_name(
            service_account_key_path, scope
        )
        service = build("sheets", "v4", credentials=creds)
        threadlocal.spreadsheets = service.spreadsheets()
        return threadlocal.spreadsheets


def document_intelligence_settings(title: str, help: str | None = None):
    document_models = {}
    if settings.AZURE_FORM_RECOGNIZER_KEY:
        document_models |= azure_document_intelligence_models()
    if settings.MISTRAL_API_KEY:
        document_models |= {"mistral-ocr": "Mistral OCR"}
    if not document_models:
        gui.session_state["document_model"] = None
        gui.error(
            "OCR is unavailable, so documents will use standard text extraction. "
            "To extract text from scanned PDFs or images, configure "
            "`AZURE_FORM_RECOGNIZER_KEY` or `MISTRAL_API_KEY` by adding your "
            "[own API key](https://github.com/GooeyAI/gooey-server/blob/master/configuration.md).",
            icon="⚠️",
            color="#ffe8b2",
        )
        return
    gui.selectbox(
        title,
        key="document_model",
        help=help,
        options=document_models,
        format_func=lambda x: f"{document_models[x]} ({x})",
    )
    gui.newline()
