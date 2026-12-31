import time

import requests
from daras_ai_v2 import safe_requests
import yarl

from daras_ai_v2 import settings
from daras_ai_v2.exceptions import UserError, raise_for_status

SAARAS_BATCH_MAX_POLLS = 360
SAARAS_BATCH_POLL_INTERVAL_SECONDS = 5
SARVAM_ASR_BASE_URL = yarl.URL("https://api.sarvam.ai/speech-to-text")


def sarvam_saaras_asr(
    *,
    model_id: str,
    audio_url: str,
    language_code: str,
    mode: str,
    with_timestamps: bool,
) -> dict:
    if not settings.SARVAM_API_KEY:
        raise UserError("Sarvam AI ASR is not configured: missing SARVAM_API_KEY")

    audio_response = safe_requests.get(audio_url)
    raise_for_status(audio_response, is_user_url=True)

    result = _sarvam_saaras_batch_asr(
        model_id=model_id,
        audio=audio_response.content,
        language_code=language_code,
        mode=mode,
        with_timestamps=with_timestamps,
    )
    return {
        "text": result["transcript"].strip(),
        "chunks": _sarvam_timestamps_to_chunks(result.get("timestamps")),
    }


def _sarvam_saaras_batch_asr(
    *,
    model_id: str,
    audio: bytes,
    language_code: str,
    mode: str,
    with_timestamps: bool,
) -> dict:
    headers = {"api-subscription-key": settings.SARVAM_API_KEY}
    filename = "audio.wav"
    job_url = SARVAM_ASR_BASE_URL / "job" / "v1"

    response = requests.post(
        str(job_url),
        headers=headers,
        json={
            "job_parameters": {
                "model": model_id,
                "mode": mode,
                "language_code": language_code,
                "with_timestamps": with_timestamps,
            }
        },
    )
    raise_for_status(response)
    job_id = response.json()["job_id"]

    response = requests.post(
        str(job_url / "upload-files"),
        headers=headers,
        json={"job_id": job_id, "files": [filename]},
    )
    raise_for_status(response)
    upload_url = response.json()["upload_urls"][filename]["file_url"]

    response = requests.put(
        upload_url,
        headers={"Content-Type": "audio/wav", "x-ms-blob-type": "BlockBlob"},
        data=audio,
    )
    raise_for_status(response)

    response = requests.post(
        str(job_url / job_id / "start"),
        headers=headers,
    )
    raise_for_status(response)

    status = _wait_for_sarvam_batch_job(job_id=job_id, headers=headers)
    job_detail = status["job_details"][0]
    if job_detail["state"] != "Success":
        raise UserError(
            job_detail.get("error_message")
            or "Sarvam AI did not produce a transcription."
        )
    output_filename = job_detail["outputs"][0]["file_name"]

    response = requests.post(
        str(job_url / "download-files"),
        headers=headers,
        json={"job_id": job_id, "files": [output_filename]},
    )
    raise_for_status(response)
    download_url = response.json()["download_urls"][output_filename]["file_url"]

    response = requests.get(download_url)
    raise_for_status(response)
    return response.json()


def _wait_for_sarvam_batch_job(*, job_id: str, headers: dict[str, str]) -> dict:
    status_url = str(SARVAM_ASR_BASE_URL / "job" / "v1" / job_id / "status")
    for _ in range(SAARAS_BATCH_MAX_POLLS):
        response = requests.get(status_url, headers=headers)
        raise_for_status(response)
        status = response.json()
        job_state = status["job_state"]
        if job_state in {"Completed", "PartiallyCompleted"}:
            return status
        if job_state == "Failed":
            raise UserError(
                status.get("error_message") or "Sarvam AI transcription failed."
            )
        time.sleep(SAARAS_BATCH_POLL_INTERVAL_SECONDS)

    raise TimeoutError("Sarvam AI batch transcription timed out.")


def _sarvam_timestamps_to_chunks(timestamps: dict | None) -> list[dict]:
    if not timestamps:
        return []
    texts = timestamps.get("chunks") or timestamps.get("words", [])
    return [
        {
            "text": text,
            "timestamp": (start, end),
            "speaker": None,
        }
        for text, start, end in zip(
            texts,
            timestamps.get("start_time_seconds", []),
            timestamps.get("end_time_seconds", []),
        )
    ]
