"""
Realistic runs for every workflow, used to test its API and its page.

Each case is the state of one run: the request params it was made with, and the output it
got. `test_every_request_param_is_covered` fails when a new workflow or a new request
param has no case here.
"""

import typing

from ai_models.models import AIModelSpec
from daras_ai_v2 import settings
from daras_ai_v2.base import BasePage
from recipes.asr_page import AsrPage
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
from recipes.embeddings_page import EmbeddingsPage
from recipes.FaceInpainting import FaceInpaintingPage
from recipes.Functions import FunctionsPage
from recipes.GoogleGPT import GoogleGPTPage
from recipes.GoogleImageGen import GoogleImageGenPage
from recipes.ImageGenPage import ImageGenPage
from recipes.ImageSegmentation import ImageSegmentationPage
from recipes.Img2Img import Img2ImgPage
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
from recipes.Translation import TranslationPage
from recipes.VideoBots import VideoBotsPage
from recipes.VideoGenPage import VideoGenPage


class WorkflowCase(typing.NamedTuple):
    page_cls: type[BasePage]
    name: str
    inputs: dict[str, typing.Any]
    outputs: dict[str, typing.Any]
    # output fields that the Run tab doesn't show, e.g. since they are under "Steps"
    not_shown: tuple[str, ...] = ()

    @property
    def id(self) -> str:
        return f"{self.page_cls.workflow.name.lower()}-{self.name}"


def create_case_data(make_example):
    """The AI models and the other workflows that the cases below refer to."""
    for page_cls in LINKED_PAGES.values():
        make_example(page_cls, {}, published_run_id=LINKED_RUN_ID)
    AIModelSpec.objects.create(
        name="test_llm",
        label="Test LLM",
        model_id="test-llm",
        category=AIModelSpec.Categories.llm,
        llm_context_window=128_000,
        llm_max_output_tokens=16_000,
        llm_is_vision_model=True,
        llm_is_thinking_model=True,
        llm_supports_json=True,
    )
    # no optional features, so pages have to hide the settings for them
    AIModelSpec.objects.create(
        name="test_basic_llm",
        label="Test Basic LLM",
        model_id="test-basic-llm",
        category=AIModelSpec.Categories.llm,
        llm_context_window=4_000,
        llm_supports_temperature=False,
    )
    for name, category in [
        ("test_video", AIModelSpec.Categories.video),
        ("test_audio", AIModelSpec.Categories.audio),
        ("test_image", AIModelSpec.Categories.image),
    ]:
        AIModelSpec.objects.create(
            name=name,
            label=name,
            model_id=name,
            category=category,
            schema=MEDIA_MODEL_SCHEMA,
        )


MEDIA_MODEL_SCHEMA = {
    "type": "object",
    "required": ["prompt"],
    "properties": {
        "prompt": {"type": "string", "title": "Prompt"},
        "image_url": {"type": "string", "title": "Image URL"},
        "resolution": {
            "type": "string",
            "title": "Resolution",
            "enum": ["480p", "720p"],
            "default": "720p",
        },
        "num_frames": {
            "type": "integer",
            "title": "Number of Frames",
            "minimum": 17,
            "maximum": 161,
            "default": 81,
        },
        "enhance_prompt": {"type": "boolean", "title": "Enhance", "default": False},
        "seed": {"anyOf": [{"type": "integer"}, {"type": "null"}], "title": "Seed"},
    },
}

LINKED_RUN_ID = "linkedrun"
LINKED_PAGES = {
    "copilot": VideoBotsPage,
    "functions": FunctionsPage,
    "doc-extract": DocExtractPage,
    "bulk": BulkRunnerPage,
    "eval": BulkEvalPage,
}
LINKED_RUNS = {
    slug: f"{settings.APP_BASE_URL}/{page_cls.canonical_slug()}/?example_id={LINKED_RUN_ID}"
    for slug, page_cls in LINKED_PAGES.items()
}

IMAGE = "https://example.com/input.png"
IMAGE_2 = "https://example.com/input-2.png"
AUDIO = "https://example.com/input.wav"
VIDEO = "https://example.com/input.mp4"
PDF = "https://example.com/input.pdf"
CSV = "https://example.com/input.csv"
OUT_IMAGE = "https://example.com/output.png"
OUT_AUDIO = "https://example.com/output.mp3"
OUT_VIDEO = "https://example.com/output.mp4"
OUT_CSV = "https://example.com/output.csv"

REFERENCES = [
    {
        "url": "https://example.com/article",
        "title": "Rice farming guide",
        "snippet": "Transplant the seedlings after 25 days.",
        "score": 0.92,
    }
]

LLM = dict(
    selected_model="test_llm",
    avoid_repetition=True,
    num_outputs=2,
    quality=1.0,
    max_tokens=512,
    sampling_temperature=0.7,
    reasoning_effort="low",
    response_format_type="json_object",
)

RAG = dict(
    task_instructions="Answer from the search results.",
    query_instructions="Rephrase the question.",
    max_references=5,
    max_context_words=200,
    scroll_jump=5,
    embedding_model="openai_3_small",
    dense_weight=0.5,
    check_document_updates=True,
)

WEB_SEARCH = dict(
    serp_search_location="us",
    serp_search_type="search",
    scaleserp_locations=["United States"],
    scaleserp_search_field="organic_results",
)

IMAGE_GEN = dict(
    negative_prompt="blurry",
    num_outputs=2,
    quality=50,
    guidance_scale=7.5,
    seed=42,
)

FACE_PADDING = dict(
    face_padding_top=1,
    face_padding_bottom=10,
    face_padding_left=2,
    face_padding_right=3,
)

SADTALKER = dict(
    still=False,
    preprocess="full",
    pose_style=3,
    expression_scale=1.2,
    ref_pose=VIDEO,
    input_yaw=[-20, 30, 10],
)

TTS_PROVIDERS = {
    "GOOGLE_TTS": dict(
        google_voice_name="en-US-Neural2-F", google_speaking_rate=1.2, google_pitch=-2.0
    ),
    "ELEVEN_LABS": dict(
        elevenlabs_voice_name="Rachel",
        elevenlabs_voice_id="21m00Tcm4TlvDq8ikWAM",
        elevenlabs_api_key="test-key",
        elevenlabs_model="eleven_multilingual_v2",
        elevenlabs_stability=0.4,
        elevenlabs_similarity_boost=0.8,
        elevenlabs_style=0.1,
        elevenlabs_speaker_boost=True,
    ),
    "UBERDUCK": dict(uberduck_voice_name="Aiden Botha", uberduck_speaking_rate=1.1),
    "BARK": dict(bark_history_prompt="en_speaker_1"),
    "AZURE_TTS": dict(azure_voice_name="en-US-JennyNeural"),
    "OPEN_AI": dict(openai_voice_name="nova", openai_tts_model="tts_1_hd"),
    "GHANA_NLP": dict(ghana_nlp_tts_language="tw"),
    "MMS_TTS": dict(mms_tts_language="hin"),
    "SARVAM": dict(
        sarvam_tts_language="hi-IN",
        sarvam_tts_speaker="shubh",
        sarvam_tts_pace=1.1,
        sarvam_tts_temperature=0.6,
    ),
    "GEMINI_TTS": dict(
        gemini_tts_model="gemini_3_8_flash_tts",
        gemini_tts_voice="Kore",
        gemini_tts_language="en-US",
        gemini_tts_style="Speak slowly",
    ),
    "INTRON": dict(
        intron_tts_language="en",
        intron_tts_accent="yoruba",
        intron_tts_gender="female",
    ),
}
ALL_TTS_SETTINGS = {
    key: value for settings in TTS_PROVIDERS.values() for key, value in settings.items()
}

COPILOT_REPLY = dict(
    final_prompt=[{"role": "user", "content": "When do I transplant rice?"}],
    output_text=["Transplant it after 25 days."],
    output_audio=[],
    output_video=[],
)

CASES = [
    WorkflowCase(
        VideoBotsPage,
        "text",
        dict(input_prompt="When do I transplant rice?", selected_model="test_llm"),
        COPILOT_REPLY,
    ),
    WorkflowCase(
        VideoBotsPage,
        "history-and-files",
        LLM
        | dict(
            input_prompt="What is wrong with this plant?",
            input_images=[IMAGE, IMAGE_2],
            input_documents=[PDF],
            document_model="prebuilt-layout",
            bot_script="You are Farmer.CHAT",
            messages=[
                {"role": "user", "content": "Hello there"},
                {"role": "assistant", "content": "How can I help?"},
            ],
            variables={"crop": "rice"},
            variables_schema={"crop": {"type": "string", "role": "user"}},
            functions=[{"url": LINKED_RUNS["functions"], "trigger": "pre"}],
            tools=["json_to_pdf"],
        ),
        COPILOT_REPLY
        | dict(
            output_text=["It has leaf blast."],
            reply_buttons=[{"id": "1", "title": "Tell me more"}],
            finish_reason=["stop"],
        ),
        not_shown=("reply_buttons",),
    ),
    WorkflowCase(
        VideoBotsPage,
        "knowledge",
        RAG
        | dict(
            input_prompt="When do I transplant rice?",
            selected_model="test_llm",
            documents=[PDF, CSV],
            doc_extract_url=LINKED_RUNS["doc-extract"],
            keyword_instructions="Extract the keywords.",
            citation_style="number",
            use_url_shortener=True,
            bulk_runs=[LINKED_RUNS["bulk"]],
        ),
        COPILOT_REPLY
        | dict(
            output_text=["Transplant it after 25 days [1]."],
            references=REFERENCES,
            final_search_query="rice transplanting time",
            final_keyword_query=["rice", "transplant"],
        ),
        not_shown=("final_search_query",),
    ),
    WorkflowCase(
        VideoBotsPage,
        "voice-and-lipsync",
        ALL_TTS_SETTINGS
        | FACE_PADDING
        | dict(
            input_audio=AUDIO,
            selected_model="test_basic_llm",
            asr_model="whisper_large_v2",
            asr_language="hi",
            asr_task="translate",
            asr_prompt="Farming",
            translation_model="google",
            user_language="hi",
            input_glossary_document=CSV,
            output_glossary_document=CSV,
            tts_provider="ELEVEN_LABS",
            lipsync_model="SadTalker",
            input_face=IMAGE,
            sadtalker_settings=SADTALKER,
        ),
        COPILOT_REPLY
        | dict(
            output_audio=[OUT_AUDIO],
            output_video=[OUT_VIDEO],
            raw_input_text="When do I transplant rice?",
            raw_tts_text=["Transplant it after 25 days."],
            raw_output_text=["Transplant it after 25 days."],
        ),
    ),
    WorkflowCase(
        DeforumSDPage,
        "zoom",
        dict(
            animation_prompts=[
                {"frame": 0, "prompt": "A seed in the soil"},
                {"frame": 50, "prompt": "A tall tree"},
            ],
            max_frames=100,
            selected_model="protogen_2_2",
            animation_mode="3D",
            zoom="0: (1.004)",
            translation_x="0:(1)",
            translation_y="0:(0)",
            rotation_3d_x="0:(0)",
            rotation_3d_y="0:(1)",
            rotation_3d_z="0:(0)",
            fps=12,
            output_width=512,
            output_height=512,
            seed=42,
        ),
        dict(output_video=OUT_VIDEO),
    ),
    WorkflowCase(
        QRCodeGeneratorPage,
        "link",
        IMAGE_GEN
        | dict(
            qr_code_data="https://example.com/menu",
            use_url_shortener=True,
            text_prompt="A bowl of ramen",
            image_prompt=IMAGE,
            image_prompt_controlnet_models=["sd_controlnet_tile"],
            image_prompt_strength=0.6,
            image_prompt_scale=1.0,
            image_prompt_pos_x=0.4,
            image_prompt_pos_y=0.6,
            selected_model="sd_1_5",
            selected_controlnet_model=["control_v1p_sd15_qrcode_monster_v2"],
            controlnet_conditioning_scale=[0.5],
            output_width=512,
            output_height=512,
            scheduler="multistep_dpm_solver",
            obj_scale=0.65,
            obj_pos_x=0.5,
            obj_pos_y=0.5,
        ),
        dict(
            output_images=[OUT_IMAGE],
            raw_images=[OUT_IMAGE],
            shortened_url="https://example.com/s",
            cleaned_qr_code=IMAGE,
        ),
    ),
    WorkflowCase(
        QRCodeGeneratorPage,
        "contact",
        dict(
            text_prompt="A bowl of ramen",
            qr_code_vcard={
                "format_name": "Ada Lovelace",
                "email": "ada@example.com",
                "tel": "+15555550100",
                "urls": ["https://example.com"],
            },
        ),
        dict(output_images=[OUT_IMAGE], raw_images=[], cleaned_qr_code=IMAGE),
        not_shown=("cleaned_qr_code",),
    ),
    WorkflowCase(
        QRCodeGeneratorPage,
        "photo-and-file",
        dict(
            text_prompt="A bowl of ramen",
            qr_code_input_image=IMAGE,
            qr_code_file=PDF,
        ),
        dict(output_images=[OUT_IMAGE], raw_images=[], cleaned_qr_code=IMAGE),
    ),
    WorkflowCase(
        RelatedQnAPage,
        "web",
        LLM
        | RAG
        | WEB_SEARCH
        | dict(
            search_query="rice farming",
            site_filter="example.com",
            max_search_urls=10,
        ),
        dict(
            output_queries=[
                {
                    "search_query": "When do I transplant rice?",
                    "output_text": ["After 25 days [1]."],
                    "serp_results": {},
                    "references": REFERENCES,
                    "final_prompt": "Answer from the search results.",
                }
            ],
            serp_results={},
        ),
    ),
    WorkflowCase(
        SEOSummaryPage,
        "article",
        LLM
        | WEB_SEARCH
        | dict(
            search_query="rice farming",
            keywords="rice, farming",
            title="How to farm rice",
            company_url="https://example.com",
            task_instructions="Write a blog post.",
            enable_html=True,
            max_search_urls=10,
            enable_crosslinks=True,
            seed=42,
        ),
        dict(
            output_content=["<h1>How to farm rice</h1>"],
            serp_results={},
            search_urls=["https://example.com/article"],
            summarized_urls=[
                {
                    "url": "https://example.com/article",
                    "title": "Rice",
                    "summary": "Rice needs water.",
                }
            ],
            final_prompt="Write a blog post.",
        ),
        not_shown=("search_urls", "summarized_urls"),
    ),
    WorkflowCase(
        BulkRunnerPage,
        "csv",
        dict(
            documents=[CSV],
            run_urls=[LINKED_RUNS["copilot"]],
            input_columns={"input_prompt": "question"},
            output_columns={"output_text": "answer"},
            eval_urls=[LINKED_RUNS["eval"]],
        ),
        dict(
            output_documents=[OUT_CSV],
            eval_runs=[LINKED_RUNS["eval"]],
            bulk_progress={"phase": "complete", "total_rows": 2, "completed_rows": 2},
            eval_progress={"current": 1, "total": 1, "workflow_title": "Eval"},
        ),
        not_shown=("output_documents",),
    ),
    WorkflowCase(
        BulkEvalPage,
        "scores",
        LLM
        | dict(
            documents=[CSV],
            eval_prompts=[{"name": "Accuracy", "prompt": "Rate from 0 to 1."}],
            agg_functions=[{"column": "score", "function": "mean"}],
            lower_is_better=False,
            array_columns=["references"],
        ),
        dict(
            output_documents=[OUT_CSV],
            final_prompts=[["Rate from 0 to 1."]],
            evaluation_results=[[{"score": 0.9, "rationale": "Correct"}]],
            aggregations=[
                [
                    {
                        "column": "score",
                        "function": "mean",
                        "count": 1,
                        "value": 0.9,
                        "eval_prompt_name": "Accuracy",
                    }
                ]
            ],
        ),
        not_shown=("evaluation_results",),
    ),
    WorkflowCase(
        DocExtractPage,
        "audio-to-sheet",
        LLM
        | dict(
            documents=[PDF, VIDEO],
            sheet_url="https://docs.google.com/spreadsheets/d/x/edit",
            document_model="prebuilt-layout",
            selected_asr_model="whisper_large_v2",
            language="hi",
            translation_model="google",
            google_translate_target="en",
            translation_source="hi",
            translation_target="en",
            glossary_document=CSV,
            task_instructions="Summarize each page.",
        ),
        dict(output_documents=[OUT_CSV]),
        not_shown=("output_documents",),
    ),
    WorkflowCase(
        CompareLLMPage,
        "two-models",
        {k: v for k, v in LLM.items() if k != "selected_model"}
        | dict(
            input_prompt="Write a haiku",
            selected_models=["test_llm", "test_basic_llm"],
        ),
        dict(
            output_text={
                "test_llm": ["Old silent pond", "A frog jumps in"],
                "test_basic_llm": ["Autumn moonlight"],
            }
        ),
    ),
    WorkflowCase(
        DocSearchPage,
        "documents",
        LLM
        | RAG
        | dict(
            search_query="When do I transplant rice?",
            keyword_query=["rice", "transplant"],
            documents=[PDF],
            doc_extract_url=LINKED_RUNS["doc-extract"],
            citation_style="number",
        ),
        dict(
            output_text=["After 25 days [1]."],
            references=REFERENCES,
            final_prompt="Answer from the search results.",
            final_search_query="rice transplanting time",
        ),
        not_shown=("final_search_query",),
    ),
    WorkflowCase(
        DocSummaryPage,
        "map-reduce",
        LLM
        | dict(
            documents=[PDF, AUDIO],
            task_instructions="Summarize this.",
            merge_instructions="Merge the summaries.",
            chain_type="map_reduce",
            selected_asr_model="whisper_large_v2",
            google_translate_target="en",
        ),
        dict(
            output_text=["Rice needs water."],
            prompt_tree=[
                {
                    "prompt": "Merge the summaries.",
                    "children": [{"prompt": "Summarize this.", "children": []}],
                }
            ],
            final_prompt="Merge the summaries.",
        ),
    ),
    WorkflowCase(
        FunctionsPage,
        "javascript",
        dict(
            code="async ({ name }) => `Hello ${name}`",
            language="javascript",
            package_json={"dependencies": {"lodash": "4.17.21"}},
            variables={"name": "Ada"},
            variables_schema={"name": {"type": "string"}},
        ),
        dict(
            return_value="Hello Ada", logs=[{"level": "log", "message": "Greeting Ada"}]
        ),
    ),
    WorkflowCase(
        FunctionsPage,
        "python",
        dict(
            code="def main(name):\n    return 1 / 0",
            language="python",
            secrets=["API_KEY"],
            python_requirements="numpy",
            gpu="T4",
            memory_scope="workspace",
            variables={"name": "Ada"},
        ),
        dict(return_value=None, error="ZeroDivisionError: division by zero"),
    ),
    WorkflowCase(
        FunctionsPage,
        "bash",
        dict(
            code="cp -v /artifacts/abc123/index.html .",
            language="bash",
            mount_files=False,
            artifacts=["abc123"],
            apt_install=["ffmpeg"],
        ),
        dict(
            return_value=1,
            error="cp: cannot create regular file",
            logs=[{"level": "log", "message": "Copying the page"}],
        ),
    ),
    WorkflowCase(
        VideoGenPage,
        "with-audio",
        dict(
            selected_models=["test_video"],
            inputs={"prompt": "A ship at sea", "resolution": "480p", "num_frames": 100},
            selected_audio_model="test_audio",
            audio_inputs={"prompt": "Waves and wind"},
        ),
        dict(output_videos={"test_video": OUT_VIDEO}),
    ),
    WorkflowCase(
        LipsyncPage,
        "sadtalker",
        FACE_PADDING
        | dict(
            selected_model="SadTalker",
            input_face=IMAGE,
            input_audio=AUDIO,
            sadtalker_settings=SADTALKER,
        ),
        dict(output_video=OUT_VIDEO, duration_sec=4.5),
    ),
    WorkflowCase(
        LipsyncTTSPage,
        "wav2lip",
        ALL_TTS_SETTINGS
        | FACE_PADDING
        | dict(
            text_prompt="Welcome to the farm",
            tts_provider="GOOGLE_TTS",
            selected_model="Wav2Lip",
            input_face=VIDEO,
            sadtalker_settings=SADTALKER,
        ),
        dict(audio_url=OUT_AUDIO, output_video=OUT_VIDEO, duration_sec=4.5),
        not_shown=("audio_url",),
    ),
    *(
        WorkflowCase(
            TextToSpeechPage,
            provider.lower(),
            dict(text_prompt="Welcome to the farm", tts_provider=provider, **settings),
            dict(audio_url=OUT_AUDIO),
        )
        for provider, settings in TTS_PROVIDERS.items()
    ),
    WorkflowCase(
        AsrPage,
        "translated-text",
        dict(
            documents=[AUDIO],
            selected_model="whisper_large_v2",
            language="hi",
            input_prompt="Farming",
            translation_model="google",
            output_format="text",
            google_translate_target="en",
            translation_source="hi",
            translation_target="en",
            glossary_document=CSV,
        ),
        dict(raw_output_text=["Namaste"], output_text=["Hello farmers"]),
        not_shown=("raw_output_text",),
    ),
    WorkflowCase(
        AsrPage,
        "json",
        dict(
            documents=[AUDIO], selected_model="whisper_large_v3", output_format="json"
        ),
        dict(
            output_text=[
                {
                    "text": "Hello farmers",
                    "chunks": [
                        {"timestamp": [0, 1.5], "text": "Hello farmers", "speaker": 0}
                    ],
                }
            ]
        ),
    ),
    WorkflowCase(
        Text2AudioPage,
        "sound",
        IMAGE_GEN
        | dict(
            text_prompt="Rain on a tin roof",
            duration_sec=5,
            sd_2_upscaling=False,
            selected_models=["audio_ldm"],
        ),
        dict(output_audios={"audio_ldm": [OUT_AUDIO]}),
    ),
    WorkflowCase(
        ImageGenPage,
        "image",
        dict(
            selected_model="test_image",
            inputs={"prompt": "A lighthouse", "image_url": IMAGE},
        ),
        dict(output_images={"test_image": [OUT_IMAGE]}),
    ),
    WorkflowCase(
        Img2ImgPage,
        "controlnet",
        IMAGE_GEN
        | dict(
            input_image=IMAGE,
            text_prompt="A lighthouse",
            selected_model="sd_1_5",
            selected_controlnet_model=["sd_controlnet_canny", "sd_controlnet_depth"],
            controlnet_conditioning_scale=[0.5, 0.8],
            output_width=512,
            output_height=768,
            prompt_strength=0.7,
            image_guidance_scale=1.2,
        ),
        dict(output_images=[OUT_IMAGE]),
    ),
    WorkflowCase(
        Img2ImgPage,
        "multiple-images",
        dict(
            input_image=[IMAGE, IMAGE_2],
            text_prompt="Combine these",
            selected_model="gpt_image_2",
            gpt_image_1_quality="high",
        ),
        dict(output_images=[OUT_IMAGE]),
    ),
    WorkflowCase(
        CompareText2ImgPage,
        "all-settings",
        IMAGE_GEN
        | dict(
            text_prompt="A lighthouse",
            selected_models=["flux_1_dev", "dall_e_3", "gpt_image_2", "sd_2"],
            output_width=1024,
            output_height=768,
            dall_e_3_quality="hd",
            dall_e_3_style="natural",
            gpt_image_1_quality="medium",
            sd_2_upscaling=True,
            scheduler="multistep_dpm_solver",
            edit_instruction="Make it night",
            image_guidance_scale=1.2,
            loras=[{"path": "https://example.com/lora.safetensors", "scale": 0.8}],
        ),
        dict(output_images={"flux_1_dev": [OUT_IMAGE], "dall_e_3": [OUT_IMAGE]}),
    ),
    WorkflowCase(
        FaceInpaintingPage,
        "portrait",
        IMAGE_GEN
        | dict(
            input_image=IMAGE,
            text_prompt="An astronaut",
            face_scale=0.3,
            face_pos_x=0.5,
            face_pos_y=0.4,
            selected_model="sd_2",
            upscale_factor=2.0,
            output_width=512,
            output_height=512,
        ),
        dict(
            resized_image=IMAGE,
            face_mask=IMAGE_2,
            diffusion_images=[OUT_IMAGE],
            output_images=[OUT_IMAGE],
        ),
        not_shown=("face_mask",),
    ),
    WorkflowCase(
        CompareUpscalerPage,
        "image",
        dict(
            input_image=IMAGE,
            scale=2,
            selected_models=["gfpgan_1_4", "real_esrgan_x2"],
            selected_bg_model="real_esrgan_x2",
        ),
        dict(output_images={"gfpgan_1_4": OUT_IMAGE, "real_esrgan_x2": OUT_IMAGE}),
    ),
    WorkflowCase(
        CompareUpscalerPage,
        "video",
        dict(input_video=VIDEO, scale=4, selected_models=["gfpgan_1_4"]),
        dict(output_videos={"gfpgan_1_4": OUT_VIDEO}),
    ),
    WorkflowCase(
        ModelTrainerPage,
        "lora",
        dict(
            selected_model="flux_lora_fast",
            inputs={
                "input_images": [IMAGE, IMAGE_2],
                "trigger_word": "TOK",
                "captions": {IMAGE: "A red house"},
                "model_type": "style",
            },
            learning_rate=0.0001,
            steps=1000,
        ),
        dict(model_url="https://example.com/lora.safetensors"),
    ),
    WorkflowCase(
        ChyronPlantPage,
        "midi",
        dict(
            midi_notes="C#1 B6 A2",
            midi_notes_prompt="Translate these notes",
            chyron_prompt="Write a chyron",
        ),
        dict(midi_translation="Hello plant", chyron_output="Plants say hello"),
    ),
    WorkflowCase(
        EmailFaceInpaintingPage,
        "send-email",
        IMAGE_GEN
        | dict(
            email_address="ada@example.com",
            twitter_handle="ada",
            text_prompt="An astronaut",
            face_scale=0.3,
            face_pos_x=0.5,
            face_pos_y=0.4,
            selected_model="sd_2",
            upscale_factor=1.0,
            output_width=512,
            output_height=512,
            should_send_email=True,
            email_from="support@example.com",
            email_cc="cc@example.com",
            email_bcc="bcc@example.com",
            email_subject="Your portrait",
            email_body="Hi {{ first_name }}",
            email_body_enable_html=True,
            fallback_email_body="Hi",
        ),
        dict(
            input_image=IMAGE,
            resized_image=IMAGE,
            face_mask=IMAGE_2,
            diffusion_images=[OUT_IMAGE],
            output_images=[OUT_IMAGE],
            email_sent=True,
        ),
        not_shown=("input_image", "resized_image", "face_mask"),
    ),
    WorkflowCase(
        GoogleGPTPage,
        "web",
        LLM
        | RAG
        | WEB_SEARCH
        | dict(
            search_query="When do I transplant rice?",
            site_filter="example.com",
            max_search_urls=10,
        ),
        dict(
            output_text=["After 25 days [1]."],
            serp_results={},
            references=REFERENCES,
            final_prompt="Answer from the search results.",
            final_search_query="rice transplanting time",
        ),
        not_shown=("final_search_query",),
    ),
    WorkflowCase(
        GoogleImageGenPage,
        "remix",
        IMAGE_GEN
        | dict(
            serp_search_location="us",
            scaleserp_locations=["United States"],
            search_query="lighthouse",
            text_prompt="A lighthouse at night",
            selected_model="sd_1_5",
            prompt_strength=0.7,
            sd_2_upscaling=False,
            image_guidance_scale=1.2,
        ),
        dict(output_images=[OUT_IMAGE], image_urls=[IMAGE], selected_image=IMAGE),
        not_shown=("image_urls", "selected_image"),
    ),
    WorkflowCase(
        ImageSegmentationPage,
        "cutout",
        dict(
            input_image=IMAGE,
            selected_model="dis",
            mask_threshold=0.5,
            rect_persepective_transform=True,
            reflection_opacity=0.2,
            obj_scale=0.8,
            obj_pos_x=0.5,
            obj_pos_y=0.5,
        ),
        dict(
            output_image=OUT_IMAGE,
            cutout_image=IMAGE_2,
            resized_image=IMAGE,
            resized_mask=IMAGE_2,
        ),
        not_shown=("output_image",),
    ),
    WorkflowCase(
        EmbeddingsPage,
        "text",
        dict(texts=["rice", "wheat"], selected_model="openai_3_small"),
        dict(embeddings=[[0.1, 0.2], [0.3, 0.4]]),
    ),
    WorkflowCase(
        EmbeddingsPage,
        "media",
        dict(
            input_images=[IMAGE],
            input_audio=[AUDIO],
            input_videos=[VIDEO],
            input_documents=[PDF],
            selected_model="gemini_embedding_2",
        ),
        dict(embeddings=[[0.1, 0.2]]),
    ),
    WorkflowCase(
        ObjectInpaintingPage,
        "product",
        IMAGE_GEN
        | dict(
            input_image=IMAGE,
            text_prompt="On a marble table",
            obj_scale=0.7,
            obj_pos_x=0.5,
            obj_pos_y=0.5,
            mask_threshold=0.7,
            selected_model="sd_2",
            output_width=512,
            output_height=512,
            sd_2_upscaling=False,
        ),
        dict(resized_image=IMAGE, obj_mask=IMAGE_2, output_images=[OUT_IMAGE]),
        not_shown=("obj_mask",),
    ),
    WorkflowCase(
        RelatedQnADocPage,
        "documents",
        LLM
        | RAG
        | WEB_SEARCH
        | dict(
            search_query="rice farming",
            keyword_query="rice",
            documents=[PDF],
            doc_extract_url=LINKED_RUNS["doc-extract"],
            citation_style="number",
        ),
        dict(
            output_queries=[
                {
                    "search_query": "When do I transplant rice?",
                    "output_text": ["After 25 days [1]."],
                    "references": REFERENCES,
                    "final_prompt": "Answer from the search results.",
                }
            ],
            serp_results={},
        ),
    ),
    WorkflowCase(
        SmartGPTPage,
        "reflexion",
        LLM
        | dict(
            input_prompt="How many towels dry in an hour?",
            cot_prompt="Think step by step",
            reflexion_prompt="Find the flaws",
            dera_prompt="Resolve the flaws",
        ),
        dict(
            output_text=["All of them."],
            prompt_tree=[{"prompt": "Think step by step", "children": []}],
        ),
    ),
    WorkflowCase(
        SocialLookupEmailPage,
        "email",
        LLM | dict(email_address="ada@example.com", input_prompt="Write an email"),
        dict(
            person_data={"first_name": "Ada"},
            final_prompt="Write an email",
            output_text=["Dear Ada"],
        ),
    ),
    WorkflowCase(
        TranslationPage,
        "glossary",
        dict(
            texts=["Namaste", "Dhanyavaad"],
            selected_model="google",
            translation_source="hi",
            translation_target="en",
            glossary_document=CSV,
        ),
        dict(output_texts=["Hello there", "Thank you"]),
    ),
]
