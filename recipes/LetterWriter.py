import typing

from pydantic.main import BaseModel

import gooey_gui as gui
from bots.models import Workflow
from daras_ai_v2.base import BasePage
from daras_ai_v2.exceptions import UserError
from daras_ai_v2.text_training_data_widget import text_training_data, TrainingDataModel


class LetterWriterPage(BasePage):
    title = "Letter Writer"
    explore_image = "https://storage.googleapis.com/dara-c1b52.appspot.com/daras_ai/media/aeb83ee8-889e-11ee-93dc-02420a000143/Youtube%20transcripts%20GPT%20extractions.png.png"
    workflow = Workflow.LETTER_WRITER
    slug_versions = ["LetterWriter"]

    class RequestModel(BasePage.RequestModel):
        action_id: str

        prompt_header: str | None = None
        example_letters: list[TrainingDataModel] | None = None

        lm_selected_api: str | None = None
        lm_selected_engine: str | None = None
        num_outputs: int | None = None
        quality: float | None = None
        lm_sampling_temperature: float | None = None

        api_http_method: str | None = None
        api_url: str | None = None
        api_headers: str | None = None
        api_json_body: str | None = None

        input_prompt: str | None = None
        strip_html_2_text: bool | None = None

    class ResponseModel(BaseModel):
        output_letters: list[str]

        response_json: typing.Any
        generated_input_prompt: str
        final_prompt: str

    def render_form_v2(self):
        gui.text_input(
            "### Action ID",
            key="action_id",
        )

        col1, col2 = gui.columns(2, gap="medium")
        with col1:
            gui.slider(
                label="Number of Outputs",
                key="num_outputs",
                min_value=1,
                max_value=4,
            )
        with col2:
            gui.slider(
                label="Quality",
                key="quality",
                min_value=1.0,
                max_value=5.0,
                step=0.1,
            )

    def render_settings(self):
        gui.write("### Model Settings")

        col1, col2 = gui.columns(2)

        with col1:
            # select text api
            api_provider_options = ["openai", "goose.ai"]
            api_provider = gui.selectbox(
                label="Language Model Provider",
                options=api_provider_options,
                key="lm_selected_api",
            )

        # set api key
        match api_provider:
            case "openai":
                engine_choices = [
                    "text-davinci-002",
                    "text-curie-001",
                    "text-babbage-001",
                    "text-ada-001",
                ]
            case "goose.ai":
                engine_choices = [
                    "gpt-neo-20b",
                    "cassandra-lit-2-7b",
                    "cassandra-lit-e2-2-7b",
                    "cassandra-lit-e3-2-7b",
                    "cassandra-lit-6-7b",
                    "cassandra-lit-e2-6-7b",
                    "cassandra-lit-e3-6-7b",
                    "convo-6b",
                    "fairseq-125m",
                    "fairseq-355m",
                    "fairseq-1-3b",
                    "fairseq-2-7b",
                    "fairseq-6-7b",
                    "fairseq-13b",
                    "gpt-j-6b",
                    "gpt-neo-125m",
                    "gpt-neo-1-3b",
                    "gpt-neo-2-7b",
                ]
            case _:
                raise ValueError()

        with col2:
            gui.selectbox(
                label="Engine",
                options=engine_choices,
                key="lm_selected_engine",
            )

        gui.slider(
            """
            ##### Model Risk Factor 

            *(Sampling Temperature)*

            Higher values allow the model to take more risks.
            Try 0.9 for more creative applications, 
            and 0 for ones with a well-defined answer. 
            """,
            key="lm_sampling_temperature",
            min_value=0.0,
            max_value=1.0,
        )

        gui.write("---")

        gui.text_area(
            """
            ### Task description
            Briefly describe the task for the language model
            """,
            key="prompt_header",
        )

        gui.write("---")

        gui.write("### Example letters")

        gui.write(
            """
            A set of example letters for the model to learn your writing style
            """
        )

        text_training_data("Talking points", "Letter", key="example_letters")

        gui.write("---")

        gui.write("### Custom API settings")

        gui.write(
            """
        Call any external API to get the talking points from an input Action ID
         
        *You can substitute the user input Action ID like so - `{{ action_id }}`*
        """
        )

        col1, col2 = gui.columns([1, 4])
        with col1:
            gui.text_input(
                "HTTP Method",
                key="api_http_method",
            )
        with col2:
            gui.text_input(
                "URL",
                key="api_url",
            )
        gui.text_area(
            "Headers as JSON (optional)",
            key="api_headers",
        )
        gui.text_area(
            "JSON Body (optional)",
            key="api_json_body",
        )

        gui.write("---")

        gui.text_area(
            """
            ##### Input Talking Points (Prompt)
    
            Specify the input prompt for the model.
    
            *You can use the powerful [glom](https://glom.readthedocs.io/en/latest/tutorial.html/) syntax to parse the API JSON response.*  
            *E.g. `This is my {{ "field.value" }}`*
            """,
            key="input_prompt",
        )
        gui.checkbox("Strip all HTML -> Text?", key="strip_html_2_text")

    def run(self, state: dict) -> typing.Iterator[str | None]:
        raise UserError("The Letter Writer workflow is deprecated and can't be run.")
        yield  # keeps run() a generator, which BasePage requires

    def render_output(self):
        gui.write("### Generated Letters")
        output_letters = gui.session_state.get(
            "output_letters",
            # this default value makes a nicer output while running :)
            [""] * gui.session_state["num_outputs"],
        )
        for idx, out in enumerate(output_letters):
            gui.text_area(
                f"output {idx}",
                label_visibility="collapsed",
                value=out,
                height=300,
                disabled=True,
            )

    def render_steps(self):
        response_json = gui.session_state.get("response_json", {})
        gui.write("**API Response**")
        gui.json(
            response_json,
            expanded=False,
        )

        input_prompt = gui.session_state.get("generated_input_prompt", "")
        gui.text_area(
            "**Input Talking Points (Prompt)**",
            value=input_prompt,
            disabled=True,
        )

        final_prompt = gui.session_state.get("final_prompt", "")
        gui.text_area(
            "**Final Language Model Prompt**",
            value=final_prompt,
            disabled=True,
            height=300,
        )
