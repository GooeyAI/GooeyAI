import typing

import gooey_gui as gui
from pydantic import BaseModel

from bots.models import Workflow
from daras_ai_v2.base import BasePage
from daras_ai_v2.exceptions import UserError, raise_for_status
from daras_ai_v2.user_url_requests import get_user_url
from daras_ai_v2.img_model_settings_widgets import img_model_settings
from daras_ai_v2.loom_video_widget import youtube_video
from daras_ai_v2.preview_img import media_preview_img
from daras_ai_v2.pydantic_validation import HttpUrlStr
from daras_ai_v2.safety_checker import safety_checker
from daras_ai_v2.stable_diffusion import (
    Img2ImgModels,
    img2img,
    SD_IMG_MAX_SIZE,
    instruct_pix2pix,
    controlnet,
    ControlNetModels,
    validate_multi_image_models,
)
from daras_ai_v2.variables_widget import render_prompt_vars


class Img2ImgPage(BasePage):
    title = "Edit An Image with AI prompt"
    explore_image = "https://storage.googleapis.com/dara-c1b52.appspot.com/daras_ai/media/bcc9351a-88d9-11ee-bf6c-02420a000166/Edit%20an%20image%20with%20AI%201.png.png"
    workflow = Workflow.IMG_2_IMG
    slug_versions = ["Img2Img", "ai-photo-editor"]

    sane_defaults = {
        "num_outputs": 1,
        "quality": 50,
        "output_width": 512,
        "output_height": 512,
        "guidance_scale": 7.5,
        "prompt_strength": 0.4,
        # "sd_2_upscaling": False,
        "seed": 42,
        "image_guidance_scale": 1.2,
        "controlnet_conditioning_scale": [1.0],
    }

    class RequestModel(BasePage.RequestModel):
        input_image: HttpUrlStr | list[HttpUrlStr] | None = None
        text_prompt: str | None = None

        selected_model: typing.Literal[tuple(e.name for e in Img2ImgModels)] | None = (
            None
        )
        selected_controlnet_model: (
            list[typing.Literal[tuple(e.name for e in ControlNetModels)]]
            | typing.Literal[tuple(e.name for e in ControlNetModels)]
            | None
        ) = None
        negative_prompt: str | None = None

        num_outputs: int | None = None
        quality: int | None = None

        output_width: int | None = None
        output_height: int | None = None

        guidance_scale: float | None = None
        prompt_strength: float | None = None
        controlnet_conditioning_scale: list[float] | None = None

        # sd_2_upscaling: bool | None
        gpt_image_1_quality: typing.Literal["low", "medium", "high"] | None = None

        seed: int | None = None

        image_guidance_scale: float | None = None

    class ResponseModel(BaseModel):
        output_images: list[HttpUrlStr]

    @classmethod
    def get_example_preferred_fields(self, state: dict) -> list[str]:
        return ["input_image", "text_prompt"]

    def related_workflows(self) -> list:
        from recipes.QRCodeGenerator import QRCodeGeneratorPage
        from recipes.ObjectInpainting import ObjectInpaintingPage
        from recipes.FaceInpainting import FaceInpaintingPage
        from recipes.CompareText2Img import CompareText2ImgPage

        return [
            QRCodeGeneratorPage,
            ObjectInpaintingPage,
            FaceInpaintingPage,
            CompareText2ImgPage,
        ]

    def render_form_v2(self):
        gui.file_uploader(
            """
            #### Input Image
            """,
            key="input_image",
            upload_meta=dict(resize=f"{SD_IMG_MAX_SIZE[0] * SD_IMG_MAX_SIZE[1]}@>"),
            accept_multiple_files=True,
            accept=["image/*"],
        )

        gui.text_area(
            """
            #### Prompt
            Describe your edits 
            """,
            key="text_prompt",
            placeholder="Iron man",
        )

    def validate_form_v2(self):
        input_image = gui.session_state.get("input_image")
        assert input_image, "Please provide an Input Image"

    def render_settings(self):
        img_model_settings(Img2ImgModels)

    def render_usage_guide(self):
        youtube_video("narcZNyuNAg")

    def render_output(self):
        output_images = gui.session_state.get("output_images", [])
        if not output_images:
            return
        gui.write("#### Output Image")
        for img in output_images:
            gui.image(img, show_download_button=True, enable_preview_dialog=True)

    def render_run_preview_output(self, state: dict):
        col1, col2 = gui.columns(2)
        with col2:
            output_images = state.get("output_images") or []
            for img in output_images:
                gui.image(
                    img,
                    caption="Generated Image",
                    previewImg=media_preview_img(img),
                )
        with col1:
            input_image = state.get("input_image") or []
            if isinstance(input_image, str):
                input_image = [input_image]
            for img in input_image:
                gui.image(
                    img,
                    caption="Input Image",
                    previewImg=media_preview_img(img),
                )
            gui.write("**Prompt**")
            gui.write("```properties\n" + state.get("text_prompt", "") + "\n```")

    def run(self, state: dict) -> typing.Iterator[str | None]:
        request: Img2ImgPage.RequestModel = self.RequestModel.model_validate(state)

        # Process variables in the text prompt
        if request.text_prompt:
            request.text_prompt = render_prompt_vars(request.text_prompt, state)

        # Process variables in the negative prompt
        if request.negative_prompt:
            request.negative_prompt = render_prompt_vars(request.negative_prompt, state)

        init_images = request.input_image
        if isinstance(init_images, str):
            init_images = [init_images]

        validate_multi_image_models(Img2ImgModels[request.selected_model], init_images)

        # Safety checker
        if not self.request.user.disable_safety_checker:
            yield "Running safety checker..."
            if request.text_prompt:
                safety_checker(text=request.text_prompt)

            for img_url in init_images:
                safety_checker(image=img_url)

        yield "Generating Image..."

        if (
            request.selected_model
            in [
                Img2ImgModels.dall_e.name,
                Img2ImgModels.gpt_image_2_5_sunburst.name,
                Img2ImgModels.gpt_image_2_5_flare.name,
                Img2ImgModels.gpt_image_2.name,
                Img2ImgModels.gpt_image_1.name,
                Img2ImgModels.gpt_image_1_5.name,
            ]
            and request.selected_controlnet_model
        ):
            raise UserError("ControlNet is not supported for OpenAI models")

        if request.selected_model == Img2ImgModels.instruct_pix2pix.name:
            state["output_images"] = instruct_pix2pix(
                prompt=request.text_prompt,
                num_outputs=request.num_outputs,
                num_inference_steps=request.quality,
                negative_prompt=request.negative_prompt,
                guidance_scale=request.guidance_scale,
                seed=request.seed,
                images=init_images,
                image_guidance_scale=request.image_guidance_scale,
                model_label=Img2ImgModels.instruct_pix2pix.value,
            )
        elif request.selected_controlnet_model:
            init_images *= len(request.selected_controlnet_model)

            state["output_images"] = controlnet(
                selected_model=request.selected_model,
                selected_controlnet_model=request.selected_controlnet_model,
                prompt=request.text_prompt,
                num_outputs=request.num_outputs,
                init_images=init_images,
                num_inference_steps=request.quality,
                negative_prompt=request.negative_prompt,
                guidance_scale=request.guidance_scale,
                seed=request.seed,
                controlnet_conditioning_scale=request.controlnet_conditioning_scale,
            )
        else:
            init_images_bytes = []
            for img_url in init_images:
                r = get_user_url(img_url)
                raise_for_status(r, is_user_url=True)
                init_images_bytes.append(r.content)
            state["output_images"] = yield from img2img(
                selected_model=request.selected_model,
                prompt=request.text_prompt,
                num_outputs=request.num_outputs,
                init_images=init_images,
                init_image_bytes=init_images_bytes,
                num_inference_steps=request.quality,
                prompt_strength=request.prompt_strength,
                negative_prompt=request.negative_prompt,
                guidance_scale=request.guidance_scale,
                seed=request.seed,
                gpt_image_1_quality=request.gpt_image_1_quality,
            )

    def get_raw_price(self, state: dict) -> int:
        selected_model = state.get("selected_model")
        match selected_model:
            case Img2ImgModels.dall_e.name:
                unit_price = 20
            case Img2ImgModels.flux_pro_kontext.name:
                unit_price = 10
            case (
                Img2ImgModels.gpt_image_1.name
                | Img2ImgModels.gpt_image_1_5.name
                | Img2ImgModels.gpt_image_2_5_sunburst.name
                | Img2ImgModels.gpt_image_2_5_flare.name
                | Img2ImgModels.gpt_image_2.name
            ):
                match state.get("gpt_image_1_quality"):
                    case "low":
                        unit_price = 26
                    case "medium":
                        unit_price = 30
                    case _:
                        unit_price = 40
            case Img2ImgModels.nano_banana.name:
                unit_price = 26
            case Img2ImgModels.nano_banana_pro.name:
                unit_price = 30
            case Img2ImgModels.nano_banana_2.name:
                unit_price = 26
            case _:
                unit_price = 5

        return unit_price * state.get("num_outputs", 1)
