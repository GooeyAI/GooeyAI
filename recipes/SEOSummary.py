import re
import typing

import gooey_gui as gui
import readability
import requests
from daras_ai_v2 import safe_requests
from furl import furl
from html_sanitizer import Sanitizer
from loguru import logger
from pydantic import BaseModel

from ai_models.models import AIModelSpec
from ai_models.llm_openapi import LLMMarker
from bots.models import Workflow
from daras_ai_v2.base import BasePage
from daras_ai_v2.exceptions import raise_for_status
from daras_ai_v2.functional import map_parallel
from daras_ai_v2.language_model import (
    run_language_model,
    calc_appx_tokens,
)
from daras_ai_v2.language_model_settings_widgets import (
    language_model_settings,
    language_model_selector,
    LanguageModelSettings,
)
from daras_ai_v2.loom_video_widget import youtube_video
from daras_ai_v2.scrollable_html_widget import scrollable_html
from daras_ai_v2.serp_search import get_links_from_serp_api
from daras_ai_v2.serp_search_locations import (
    serp_search_settings,
    SerpSearchLocation,
    SerpSearchType,
)
from daras_ai_v2.settings import EXTERNAL_REQUEST_TIMEOUT_SEC
from recipes.GoogleGPT import GoogleSearchMixin

KEYWORDS_SEP = re.compile(r"[\n,]")

STOP_SEQ = "$" * 10

BANNED_HOSTS = [
    # youtube generally returns garbage
    "www.youtube.com",
    "youtube.com",
    "youtu.be",
]

sanitizer = Sanitizer(
    # https://github.com/matthiask/html-sanitizer/#settings
    settings={
        # don't really need any HTML attributes (e.g. href is useless because GPT doesn't know its URLs)
        "attributes": {},
    },
)


class SEOSummaryPage(BasePage):
    title = "Create a perfect SEO-optimized Title & Paragraph"
    explore_image = "https://storage.googleapis.com/dara-c1b52.appspot.com/daras_ai/media/85f38b42-88d6-11ee-ad97-02420a00016c/Create%20SEO%20optimized%20content%20option%202.png.png"
    workflow = Workflow.SEO_SUMMARY
    slug_versions = ["SEOSummary", "seo-paragraph-generator"]

    sane_defaults = dict(
        search_query="rugs",
        keywords="outdoor rugs,8x10 rugs,rug sizes,checkered rugs,5x7 rugs",
        title="Ruggable",
        company_url="https://ruggable.com",
        serp_search_type=SerpSearchType.SEARCH,
        serp_search_location=SerpSearchLocation.UNITED_STATES,
        enable_html=False,
        sampling_temperature=0.8,
        max_tokens=1024,
        num_outputs=1,
        quality=1.0,
        max_search_urls=10,
        task_instructions="I will give you a URL and focus keywords and using the high ranking content from the google search results below you will write 500 words for the given url.",
        avoid_repetition=True,
        enable_crosslinks=False,
        seed=42,
        # enable_blog_mode=False,
    )

    class RequestModelBase(BaseModel):
        search_query: str
        keywords: str
        title: str
        company_url: str

        task_instructions: str | None = None

        enable_html: bool | None = None

        selected_model: LLMMarker | None = None

        max_search_urls: int | None = None

        enable_crosslinks: bool | None = None
        # generate_lead_image: bool | None
        # enable_blog_mode: bool | None

        seed: int | None = None

    class RequestModel(GoogleSearchMixin, LanguageModelSettings, RequestModelBase):
        pass

    class ResponseModel(BaseModel):
        output_content: list[str]

        serp_results: dict
        search_urls: list[str]
        summarized_urls: list[dict]
        final_prompt: str

    def related_workflows(self):
        from recipes.SocialLookupEmail import SocialLookupEmailPage
        from recipes.GoogleImageGen import GoogleImageGenPage
        from recipes.DocSearch import DocSearchPage
        from recipes.GoogleGPT import GoogleGPTPage

        return [
            GoogleGPTPage,
            DocSearchPage,
            SocialLookupEmailPage,
            GoogleImageGenPage,
        ]

    def render_usage_guide(self):
        youtube_video("8VDYTYWhOaw")

    def render_form_v2(self):
        gui.write("#### Inputs")
        gui.text_input("Google Search Query", key="search_query")
        gui.text_input("Website Name", key="title")
        gui.text_input("Website URL", key="company_url")
        gui.text_area("Focus Keywords *(optional)*", key="keywords")

    def validate_form_v2(self):
        assert gui.session_state["search_query"], "Please provide Google Search Query"
        assert gui.session_state["title"], "Please provide Website Name"
        assert gui.session_state["company_url"], "Please provide Website URL"
        # assert gui.session_state["keywords"], "Please provide Focus Keywords"

    def render_settings(self):
        gui.text_area(
            "### Task Instructions",
            key="task_instructions",
            height=300,
        )

        # gui.checkbox("Blog Generator Mode", key="enable_blog_mode")
        gui.checkbox("Enable Internal Cross-Linking", key="enable_crosslinks")
        gui.checkbox("Enable HTML Formatting", key="enable_html")

        selected_model = language_model_selector()
        language_model_settings(selected_model)

        gui.write("---")

        serp_search_settings()

    def render_output(self):
        output_content = gui.session_state.get("output_content")
        if output_content:
            gui.write("#### Generated Content")
            for idx, text in enumerate(output_content):
                if gui.session_state.get("enable_html"):
                    scrollable_html(text)
                else:
                    gui.text_area(
                        f"output {idx}",
                        label_visibility="collapsed",
                        value=text,
                        height=300,
                        disabled=True,
                    )

        else:
            gui.div()

    def render_steps(self):
        col1, col2 = gui.columns(2)

        with col1:
            serp_results = gui.session_state.get(
                "serp_results", gui.session_state.get("scaleserp_results")
            )
            if serp_results:
                gui.write("**Web Search Results**")
                gui.json(serp_results)

        with col2:
            search_urls = gui.session_state.get("search_urls")
            if search_urls:
                gui.write("**Search URLs**")
                gui.json(search_urls, expanded=False)
            else:
                gui.div()

        summarized_urls = gui.session_state.get("summarized_urls")
        if summarized_urls:
            gui.write("**Summarized URLs**")
            gui.json(summarized_urls, expanded=False)
        else:
            gui.div()

        final_prompt = gui.session_state.get("final_prompt")
        if final_prompt:
            gui.text_area(
                "Final Prompt",
                value=final_prompt,
                height=400,
                disabled=True,
            )
        else:
            gui.div()

    def render_run_preview_output(self, state: dict):
        gui.write(
            f"""
            Search Query `{state.get("search_query", "")}` \\
            Company Name `{state.get("title", "")}` \\
            Company URL `{state.get("company_url", "")}` \\
            Focus Keywords `{state.get("keywords", "")}`
            """
        )

        output_content = state.get("output_content")
        if output_content:
            if state.get("enable_html"):
                scrollable_html(output_content[0], height=300)
            else:
                gui.text_area(
                    "Generated Content",
                    value=output_content[0],
                    height=200,
                    disabled=True,
                )

    def run(self, state: dict) -> typing.Iterator[str | None]:
        request: SEOSummaryPage.RequestModel = self.RequestModel.model_validate(state)

        yield "Googling..."

        serp_results, links = get_links_from_serp_api(
            request.search_query,
            search_type=request.serp_search_type,
            search_location=request.serp_search_location,
        )
        state["serp_results"] = serp_results
        state["search_urls"] = [it.url for it in links]

        yield from _gen_final_prompt(request, state)

        yield f"Generating content using {AIModelSpec.objects.get(name=request.selected_model).label}..."

        output_content = _run_lm(request, state["final_prompt"])

        if request.enable_crosslinks:
            yield "Cross-linking keywords..."
            output_content = _crosslink_keywords(output_content, request)

        state["output_content"] = output_content


def _crosslink_keywords(output_content, request):
    relevant_keywords = []

    for text in output_content:
        for keyword in KEYWORDS_SEP.split(request.keywords):
            keyword = keyword.strip()
            if not keyword:
                continue
            escaped = re.escape(keyword)
            if not re.search(pattern=escaped, string=text, flags=re.IGNORECASE):
                continue
            relevant_keywords.append(keyword)

    if not relevant_keywords:
        return output_content

    host = furl(request.company_url).host

    all_results = map_parallel(
        lambda keyword: get_links_from_serp_api(
            f"site:{host} {keyword}",
            search_type=request.serp_search_type,
            search_location=request.serp_search_location,
        )[1],
        relevant_keywords,
    )

    for keyword, results in zip(relevant_keywords, all_results):
        try:
            href = results[0].url
        except (IndexError, KeyError):
            continue

        escaped = re.escape(keyword)
        for idx, text in enumerate(output_content):
            output_content[idx] = re.sub(
                pattern=escaped,
                repl=f'<a href="{href}">{keyword}</a>',
                string=text,
                flags=re.IGNORECASE,
            )

    return output_content


def _run_lm(request: SEOSummaryPage.RequestModel, final_prompt: str) -> list[str]:
    return run_language_model(
        model=request.selected_model,
        quality=request.quality,
        num_outputs=request.num_outputs,
        temperature=request.sampling_temperature,
        prompt=final_prompt,
        max_tokens=request.max_tokens,
        stop=[STOP_SEQ],
        avoid_repetition=request.avoid_repetition,
        response_format_type=request.response_format_type,
        reasoning_effort=request.reasoning_effort,
    )


def _gen_final_prompt(
    request: SEOSummaryPage.RequestModel,
    state: dict,
) -> str:
    state["summarized_urls"] = summarized_urls = []

    padded_stop_seq = f"\n\n{STOP_SEQ}\n\n"

    end_input_prompt = "\n".join(
        [
            "Rank: 1",
            "Company Name: " + request.title,
            "Company URL: " + request.company_url,
            "Topic: " + request.search_query,
            "Focus Keywords: " + request.keywords,
            "Article: " + padded_stop_seq,
        ]
    )

    max_allowed_tokens = (
        AIModelSpec.objects.get(name=request.selected_model).llm_context_window
        - request.max_tokens
        - calc_appx_tokens(end_input_prompt)
    )

    state["final_prompt"] = request.task_instructions.strip() + "\n\n"

    for idx, url in enumerate(state["search_urls"]):
        yield f"Summarizing {url}..."

        summary_dict = _summarize_url(url, request.enable_html)
        if not summary_dict:
            continue

        summarized_urls.append(summary_dict)

        clean_summary = summary_dict["summary"].replace(STOP_SEQ, "")
        padded_summary = padded_stop_seq + clean_summary + padded_stop_seq

        next_prompt_part = "\n".join(
            [
                "Rank: " + str(idx + 1),
                "Company Name: " + summary_dict["title"],
                "Company URL: " + summary_dict["url"],
                "Article: " + padded_summary,
            ]
        )

        # used too many tokens, abort!
        if (
            calc_appx_tokens(state["final_prompt"] + next_prompt_part)
            > max_allowed_tokens
        ):
            continue

        state["final_prompt"] += next_prompt_part

    # add inputs
    state["final_prompt"] += end_input_prompt


def _summarize_url(url: str, enable_html: bool):
    from lxml import etree

    try:
        title, summary = _call_summarize_url(url)
    except (requests.RequestException, etree.LxmlError) as e:
        logger.warning(f"ignore error while downloading {url}: {e}")
        return None
    if not summary:
        return None

    title = html_to_text(title)
    if enable_html:
        summary = sanitizer.sanitize(summary)
    else:
        summary = html_to_text(summary)

    title = title.strip()
    summary = summary.strip()
    if not summary:
        return None

    return {
        "url": url,
        "title": title,
        "summary": summary,
    }


def html_to_text(text):
    from bs4 import BeautifulSoup

    return BeautifulSoup(text, "html.parser").get_text(separator=" ", strip=True)


def _call_summarize_url(url: str) -> tuple[str | None, str | None]:
    r = safe_requests.get(
        url,
        use_scraping_proxy=True,
        timeout=EXTERNAL_REQUEST_TIMEOUT_SEC,
    )
    raise_for_status(r)
    # we only support HTML for now
    if "text/html" not in r.headers.get("content-type", ""):
        return None, None
    doc = readability.Document(r.text)
    return doc.title(), doc.summary()
