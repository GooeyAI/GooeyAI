import re
import typing

from bots.models import Workflow
from daras_ai_v2.base import BasePage
from recipes.BulkEval import BulkEvalPage
from recipes.BulkRunner import BulkRunnerPage
from recipes.ChyronPlant import ChyronPlantPage
from recipes.CompareLLM import CompareLLMPage
from recipes.CompareText2Img import CompareText2ImgPage
from recipes.CompareUpscaler import CompareUpscalerPage
from recipes.DeforumSD import DeforumSDPage
from recipes.DocExtract import DocExtractPage
from recipes.DocSearch import DocSearchPage
from recipes.DocSummary import DocSummaryPage
from recipes.EmailFaceInpainting import EmailFaceInpaintingPage
from recipes.FaceInpainting import FaceInpaintingPage
from recipes.Functions import FunctionsPage
from recipes.GoogleGPT import GoogleGPTPage
from recipes.GoogleImageGen import GoogleImageGenPage
from recipes.ImageGenPage import ImageGenPage
from recipes.ImageSegmentation import ImageSegmentationPage
from recipes.Img2Img import Img2ImgPage
from recipes.LetterWriter import LetterWriterPage
from recipes.Lipsync import LipsyncPage
from recipes.LipsyncTTS import LipsyncTTSPage
from recipes.ModelTrainer import ModelTrainerPage
from recipes.ObjectInpainting import ObjectInpaintingPage
from recipes.QRCodeGenerator import QRCodeGeneratorPage
from recipes.RelatedQnA import RelatedQnAPage
from recipes.RelatedQnADoc import RelatedQnADocPage
from recipes.SEOSummary import SEOSummaryPage
from recipes.SmartGPT import SmartGPTPage
from recipes.SocialLookupEmail import SocialLookupEmailPage
from recipes.Text2Audio import Text2AudioPage
from recipes.TextToSpeech import TextToSpeechPage
from recipes.VideoGenPage import VideoGenPage
from recipes.Website import WebsitePage
from recipes.VideoBots import VideoBotsPage
from recipes.asr_page import AsrPage
from recipes.embeddings_page import EmbeddingsPage
from recipes.VideoBotsStats import VideoBotsStatsPage
from recipes.Translation import TranslationPage

# note: the ordering here matters!
all_home_pages_by_category: dict[str, list[typing.Type[BasePage]]] = {
    "Featured": [
        VideoBotsPage,
        DeforumSDPage,
        QRCodeGeneratorPage,
    ],
    "Marketing & SEO": [
        RelatedQnAPage,
        SEOSummaryPage,
    ],
    "LLMs, RAG, & Synthetic Data": [
        BulkRunnerPage,
        BulkEvalPage,
        DocExtractPage,
        CompareLLMPage,
        DocSearchPage,
        DocSummaryPage,
        FunctionsPage,
    ],
    "Videos, Lipsync, & Speech": [
        VideoGenPage,
        LipsyncPage,
        LipsyncTTSPage,
        TextToSpeechPage,
        AsrPage,
        Text2AudioPage,
    ],
    "Images": [
        ImageGenPage,
        Img2ImgPage,
        CompareText2ImgPage,
        FaceInpaintingPage,
        CompareUpscalerPage,
        ModelTrainerPage,
    ],
}

all_home_pages: list[typing.Type[BasePage]] = [
    page for page_group in all_home_pages_by_category.values() for page in page_group
]

# hidden UI pages (that don't have api and don't show up in /explore)
all_hidden_pages = [
    VideoBotsStatsPage,
]

# what people make, rather than run: pages and versions like any workflow, but no API
all_artifact_pages = [
    WebsitePage,
]

# exposed as API
all_api_pages = all_home_pages.copy() + [
    ChyronPlantPage,
    EmailFaceInpaintingPage,
    GoogleGPTPage,
    GoogleImageGenPage,
    ImageSegmentationPage,
    EmbeddingsPage,
    ObjectInpaintingPage,
    RelatedQnADocPage,
    SmartGPTPage,
    SocialLookupEmailPage,
    TranslationPage,
]

# deprecated pages (no api, can't be run; kept so that existing runs still resolve)
all_deprecated_pages = [
    LetterWriterPage,
]

# pytest suite
all_test_pages = all_api_pages.copy()


def normalize_slug(page_slug):
    return re.sub(r"[-_]", "", page_slug.lower())


page_slug_map: dict[str, typing.Type[BasePage]] = {
    normalize_slug(slug): page
    for page in (
        all_api_pages + all_hidden_pages + all_artifact_pages + all_deprecated_pages
    )
    for slug in page.slug_versions
} | {
    str(page.workflow.value): page
    for page in (all_api_pages + all_artifact_pages + all_deprecated_pages)
}

workflow_map: dict[Workflow, typing.Type[BasePage]] = {
    page.workflow: page
    for page in (all_api_pages + all_artifact_pages + all_deprecated_pages)
}
