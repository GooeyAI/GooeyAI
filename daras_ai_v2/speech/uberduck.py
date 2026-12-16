from __future__ import annotations

import json
import time

import requests

from daras_ai_v2 import settings
from daras_ai_v2.exceptions import raise_for_status

UBERDUCK_VOICES = {
    "Aiden Botha": "b01cf18d-0f10-46dd-adc6-562b599fdae4",
    "Angus": "7d29a280-8a3e-4c4b-9df4-cbe77e8f4a63",
    "Damon Edwards Deep": "df71a60f-1294-4cf1-bd5d-a7e6d7350178",
    "General Herring": "818bc1dd-1d34-4205-81a8-5e32dfec3e2b",
    "Zeus": "92022a27-75fb-4e15-90ca-95095a82f5ee",
    "Rose": "e76808ae-e81d-46a1-97cd-29bc3783d25b",
    "Davo": "23fb3c48-4115-4525-84c8-90dba2c290d6",
    "Kiwi": "769bdb7a-2763-4e2a-a4e5-d237727e033e",
    "Bertie": "080e856b-6fcd-4010-bd3a-3bc0712037a3",
    "Jake Turner": "13c0b24a-abff-4c30-9729-7250844ef314",
    "Carolyn Samuelson": "60c910d0-d924-4f74-a47c-6c9e44e2bb8b",
}


def uberduck_tts(text: str, tts_settings: dict) -> bytes:
    """The speech as a wav."""
    voicemodel_uuid = (
        UBERDUCK_VOICES.get(tts_settings.get("uberduck_voice_name"))
        or UBERDUCK_VOICES["Aiden Botha"]
    ).strip()
    response = requests.post(
        "https://api.uberduck.ai/speak",
        auth=(settings.UBERDUCK_KEY, settings.UBERDUCK_SECRET),
        json={
            "voicemodel_uuid": voicemodel_uuid,
            "speech": text,
            "pace": tts_settings.get("uberduck_speaking_rate", 1.0),
        },
    )
    raise_for_status(response)
    file_uuid = json.loads(response.text)["uuid"]
    while True:
        data = requests.get(f"https://api.uberduck.ai/speak-status?uuid={file_uuid}")
        path = json.loads(data.text)["path"]
        if path:
            return requests.get(path).content
        time.sleep(0.1)
