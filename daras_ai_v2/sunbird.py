import aifail
import requests

from daras_ai_v2 import settings
from daras_ai_v2.exceptions import UserError, raise_for_status

SUNBIRD_MAX_UPLOAD_BYTES = 25_000_000
SUNBIRD_TRANSLATE_MAX_LEN = 5_000
SUNBIRD_TTS_MAX_INPUT_CHARS = 2_000

# https://docs.sunbird.ai/guides/speech-to-text
SUNFLOWER_ASR_SUPPORTED = {
    "ach", "afr", "aka", "amh", "bam", "bem", "ber", "cgg", "dag", "dga", "eng", "ewe", "fra", "ful", "hau", "ibo",
    "kab", "kau", "kik", "kin", "kln", "koo", "kpo", "led", "lgg", "lin", "lth", "lug", "luo", "luy", "mlg", "myx",
    "nbl", "nya", "nyn", "orm", "pcm", "ruc", "rwm", "sna", "som", "sot", "swa", "teo", "tsn", "ttj", "wol", "xho",
    "xog", "yor", "zul",
}  # fmt: skip

# https://docs.sunbird.ai/guides/translation
SUNFLOWER_MT_SUPPORTED = {
    "ach", "adh", "afr", "aka", "alz", "amh", "bam", "bem", "ber", "bfa", "cgg", "dag", "dga", "din", "eng", "ewe",
    "ful", "gwr", "hau", "ibo", "ikx", "kab", "kau", "kdi", "kdj", "keo", "kik", "kin", "kln", "koo", "kpz", "laj",
    "led", "lgg", "lin", "lsm", "luc", "lug", "luo", "luy", "mhi", "mlg", "myx", "nbl", "nuj", "nya", "nyn", "nyo",
    "orm", "pcm", "pok", "rub", "ruc", "run", "rwm", "sna", "som", "sot", "swa", "teo", "tlj", "tsn", "ttj", "wol",
    "xho", "xog", "yor", "zul",
}  # fmt: skip

# the first voice of a language is its default
# https://docs.sunbird.ai/guides/text-to-speech
SUNBIRD_TTS_VOICES = {
    "ach": ["Akello", "Okello", "Opio", "Oola", "Aber"],
    "afr": ["Ilse"],
    "eng": ["Grace", "Olivia", "Daniel"],
    "ewe": ["Kossi"],
    "ful": ["Aissatou", "Mariama", "Ibrahima"],
    "hau": ["Zainab", "Sani", "Maryam", "Hadiza"],
    "ibo": ["Chukwuemeka", "Obinna", "Chinedu"],
    "kik": ["Mwangi", "Nyambura"],
    "kin": ["Keza"],
    "lin": ["Nzambe"],
    "lug": ["Namuli", "Kato", "Nakato", "Wasswa", "Babirye", "Kizza", "Ssemanda", "Nalukwago"],
    "nyn": ["Grace", "Tumusiime", "Byaruhanga", "Kabasinga", "Rukundo"],
    "swa": ["Rehema", "Salim"],
    "teo": ["Apio"],
    "xho": ["Thembeka"],
    "yor": ["Olumide", "Bisola", "Ayodeji"],
}  # fmt: skip


def sunbird_asr(
    *, filename: str, audio: bytes, language: str, with_timestamps: bool
) -> dict:
    """Transcribe the audio, as {text, chunks}."""
    result = _sunbird_post(
        "/tasks/audio/transcriptions",
        data={"language": language, "timestamps": str(with_timestamps).lower()},
        files={"audio": (filename, audio)},
    )
    if result.get("was_audio_trimmed"):
        raise UserError("The audio is too long for Sunflower ASR (Sunbird AI).")
    chunks = [
        {
            "timestamp": (segment["start"], segment["end"]),
            "text": segment["text"],
            "speaker": None,
        }
        for segment in result.get("segments") or []
    ]
    return {"text": result.get("audio_transcription") or "", "chunks": chunks}


def sunbird_translate(
    text: str, target_language: str, source_language: str | None
) -> str:
    body = {"text": text, "target_language": target_language}
    if source_language:
        body["source_language"] = source_language
    output = _sunbird_post("/tasks/translate", json=body).get("output") or {}
    if output.get("Error"):
        raise ValueError(f"Sunbird AI translation failed: {output['Error']}")
    return output.get("translated_text") or output["text"]


def sunbird_tts(*, text: str, language: str, voice: str) -> bytes:
    """The speech as a wav."""
    result = _sunbird_post(
        "/tasks/audio/speech",
        json={
            "text": text,
            "language": language,
            "voice": voice,
            "response_mode": "url",
        },
    )
    response = requests.get(result["audio_url"])
    raise_for_status(response)
    return response.content


@aifail.retry_if(aifail.http_should_retry)
def _sunbird_post(path: str, **kwargs) -> dict:
    if not settings.SUNBIRD_API_KEY:
        raise UserError("Sunbird AI is not configured: missing SUNBIRD_API_KEY")
    response = requests.post(
        "https://api.sunbird.ai" + path,
        headers={"Authorization": f"Bearer {settings.SUNBIRD_API_KEY}"},
        **kwargs,
    )
    raise_for_status(response)
    return response.json()
