from __future__ import annotations

import base64
import tempfile
import threading

from furl import furl
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect, ClientConnection

from ai_models.llm_endpoints import get_llm_endpoint
from ai_models.models import AIModelSpec
from daras_ai.image_input import upload_file_from_bytes
from daras_ai_v2.asr import audio_url_to_wav
from daras_ai_v2.exceptions import ffmpeg
from daras_ai_v2.language_model_openai_realtime import RealtimeSession
from daras_ai_v2.output_filename import get_output_filename
from functions.base_llm_tool import BaseLLMTool
from .language_model_openai_ws_tools import send_json, recv_json, send_recv_json


threadlocal = threading.local()


def run_openai_audio(
    *,
    model: AIModelSpec,
    audio_url: str | None,
    audio_session_extra: dict | None,
    messages: list,
    tools: list[BaseLLMTool] | None = None,
    start_chunk_size: int = 50,
    stop_chunk_size: int = 400,
    step_chunk_size: int = 300,
):
    openai_ws, created = get_or_create_ws(model)

    twilio_ws = None
    audio_data = None
    if is_realtime_audio_url(audio_url):
        # if the audio_url is a websocket url, connect to it
        twilio_ws = connect(audio_url)
        audio_session_extra = (audio_session_extra or {}) | {
            "input_audio_format": {"type": "audio/pcmu"},
            "output_audio_format": {"type": "audio/pcmu"},
            "turn_detection": {"type": "server_vad"},
        }
    elif audio_url and created:
        # only send audio if we are creating a new session
        wav_bytes = audio_url_to_wav(audio_url)[0]
        audio_data = base64.b64encode(wav_bytes).decode()

    has_tool_calls = False
    try:
        init_ws_session(
            ws=openai_ws,
            created=created,
            audio_data=audio_data,
            audio_session_extra=audio_session_extra,
            messages=messages,
            tools=tools,
        )
        if twilio_ws:
            for entry in RealtimeSession(
                twilio_ws, openai_ws, tools, messages, audio_url, model
            ).stream():
                yield [entry]
        else:
            send_json(openai_ws, {"type": "response.create"})
            for entry in stream_ws_response(
                ws=openai_ws,
                model=model,
                wait_for_transcript=bool(audio_data),
                start_chunk_size=start_chunk_size,
                stop_chunk_size=stop_chunk_size,
                step_chunk_size=step_chunk_size,
            ):
                if entry.get("tool_calls"):
                    has_tool_calls = True
                yield [entry]
    except ConnectionClosed:
        pass
    finally:
        if has_tool_calls:
            threadlocal._realtime_ws = openai_ws
        else:
            openai_ws.close()
            try:
                del threadlocal._realtime_ws
            except AttributeError:
                pass
        if twilio_ws:
            twilio_ws.close()


def is_realtime_audio_url(url: str | None) -> bool:
    """
    Check if the given URL is a Realtime audio URL.
    This function checks if the URL starts with 'ws://' or 'wss://'
    """
    return bool(url and url.startswith(("ws://", "wss://")))


def get_or_create_ws(model) -> tuple[ClientConnection, bool]:
    try:
        ws = threadlocal._realtime_ws
        created = False
    except AttributeError:
        endpoint = get_llm_endpoint(model)
        ws = connect(
            furl(
                endpoint.base_url.rstrip("/") + "/realtime",
                scheme="wss",
                query_params={"model": model.model_id},
            ).url,
            additional_headers={
                "Authorization": "Bearer " + endpoint.get_api_key(),
            },
        )
        created = True
    return ws, created


def init_ws_session(
    ws: ClientConnection,
    created: bool,
    audio_data: str | None,
    audio_session_extra: dict | None,
    messages: list,
    tools: list[BaseLLMTool] | None = None,
):
    from daras_ai_v2.language_model import get_entry_text, msgs_to_prompt_str

    if not created:
        # Keep the persistent session in sync with tools activated since the
        # previous response, then send back the most recent tool outputs.
        if tools:
            send_recv_json(
                ws,
                {
                    "type": "session.update",
                    "session": {
                        "type": "realtime",
                        "tools": [tool.spec_openai_audio for tool in tools],
                    },
                },
            )
        for entry in reversed(messages):
            if entry.get("role") != "tool":
                break
            send_recv_json(
                ws,
                {
                    "type": "conversation.item.create",
                    "item": {
                        "type": "function_call_output",
                        "call_id": entry.get("tool_call_id"),
                        "output": entry.get("content"),
                    },
                },
            )
        return

    # wait for the initial response
    recv_json(ws)

    system_message = "\n\n".join(
        get_entry_text(entry) for entry in messages if entry.get("role") == "system"
    )
    conversation = [
        entry for entry in messages if entry.get("role") in {"user", "assistant"}
    ]
    if conversation:
        system_message += (
            "Previous Conversation Transcript:\n----------\n"
            + msgs_to_prompt_str(conversation)
        )

    # https://platform.openai.com/docs/api-reference/realtime-client-events/session/update
    session_data = {
        "type": "realtime",
        "instructions": system_message,
        "audio": {
            "input": {
                "transcription": {"model": "whisper-1"},
                "turn_detection": None,
            },
        },
    }
    if audio_session_extra:
        audio_output = {}

        if turn_detection := audio_session_extra.get("turn_detection"):
            session_data["audio"]["input"]["turn_detection"] = turn_detection
        if input_audio_format := audio_session_extra.get("input_audio_format"):
            session_data["audio"]["input"]["format"] = input_audio_format
        if output_audio_format := audio_session_extra.get("output_audio_format"):
            audio_output["format"] = output_audio_format
        if voice := audio_session_extra.get("voice"):
            audio_output["voice"] = voice
        if audio_output:
            session_data["audio"]["output"] = audio_output
    if tools:
        session_data["tools"] = [tool.spec_openai_audio for tool in tools]
    send_recv_json(ws, {"type": "session.update", "session": session_data})

    if audio_data:
        send_json(ws, {"type": "input_audio_buffer.append", "audio": audio_data})
        send_recv_json(ws, {"type": "input_audio_buffer.commit"})


def stream_ws_response(
    ws: ClientConnection,
    model: AIModelSpec,
    wait_for_transcript: bool,
    start_chunk_size: int = 50,
    stop_chunk_size: int = 400,
    step_chunk_size: int = 300,
):
    from daras_ai_v2.language_model import is_llm_chunk_large_enough
    from usage_costs.models import ModelSku
    from usage_costs.cost_utils import record_cost_auto

    output_pcm = b""
    input_audio_transcript = None
    output = None
    entry: dict = {"role": "assistant", "content": "", "chunk": ""}
    chunk_size = start_chunk_size

    while output is None or (wait_for_transcript and input_audio_transcript is None):
        event = recv_json(ws)
        match event.get("type"):
            case (
                "response.output_audio_transcript.delta" | "response.output_text.delta"
            ):
                entry["chunk"] += event["delta"]
                if is_llm_chunk_large_enough(entry, chunk_size):
                    # increase the chunk size, but don't go over the max
                    chunk_size = min(chunk_size + step_chunk_size, stop_chunk_size)
                    # stream the chunk
                    yield entry

            case "response.output_audio.delta":
                output_pcm += base64.b64decode(event["delta"])

            case "conversation.item.input_audio_transcription.completed":
                input_audio_transcript = event["transcript"]

            case "response.done":
                output = event["response"]["output"]
                entry["tool_calls"] = [
                    {
                        "id": entry["call_id"],
                        "type": "function",
                        "function": {
                            "name": entry["name"],
                            "arguments": entry["arguments"],
                        },
                    }
                    for entry in output
                    if entry.get("type") == "function_call"
                ]
                usage = event["response"]["usage"]
                if usage:
                    record_cost_auto(
                        model=model.model_id,
                        sku=ModelSku.llm_prompt,
                        quantity=usage["input_tokens"],
                    )
                    record_cost_auto(
                        model=model.model_id,
                        sku=ModelSku.llm_completion,
                        quantity=usage["output_tokens"],
                    )

    # add the leftover chunks
    entry["content"] += entry["chunk"]
    if input_audio_transcript is not None:
        entry["input_audio_transcript"] = input_audio_transcript

    if output_pcm:
        with (
            tempfile.NamedTemporaryFile(suffix=".pcm") as infile,
            tempfile.NamedTemporaryFile(suffix=".mp3") as outfile,
        ):
            infile.write(output_pcm)
            infile.flush()
            ffmpeg(
                "-f", "s16le", "-ar", "24k", "-ac", "1", "-i", infile.name, outfile.name
            )
            audio_data = outfile.read()
        entry["audio_url"] = upload_file_from_bytes(
            get_output_filename(".mp3", model_label=model.label),
            audio_data,
            "audio/mpeg",
        )

    yield entry
