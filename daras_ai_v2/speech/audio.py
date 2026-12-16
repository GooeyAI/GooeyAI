from __future__ import annotations

import multiprocessing
import os.path
import tempfile

import requests
from furl import furl

from daras_ai.image_input import is_gs_upload_url, upload_file_from_bytes
from daras_ai_v2.exceptions import (
    UserError,
    call_cmd,
    ffmpeg,
    ffprobe,
    raise_for_status,
)
from daras_ai_v2.gdrive_downloader import (
    gdrive_download,
    gdrive_metadata,
    is_gdrive_url,
    url_to_gdrive_file_id,
)
from daras_ai_v2.scraping_proxy import SCRAPING_PROXIES, get_scraping_proxy_cert_path
from daras_ai_v2.speech.types import AsrChunk

# 16kHz, 16-bit, mono
FFMPEG_WAV_ARGS = ["-vn", "-acodec", "pcm_s16le", "-ac", "1", "-ar", "16000"]


def audio_url_to_wav_url(audio_url: str) -> tuple[str, int, float]:
    """The url of the audio as a wav, its size in bytes and its duration in seconds."""
    from daras_ai_v2.vector_search import is_yt_dlp_able_url

    if is_gdrive_url(furl(audio_url)):
        meta: dict[str, str] = gdrive_metadata(url_to_gdrive_file_id(furl(audio_url)))
        anybytes, _ = gdrive_download(
            furl(audio_url), meta.get("mimeType", "audio/wav")
        )
        wavbytes, size, duration = audio_bytes_to_wav(anybytes)
        audio_url = upload_file_from_bytes(
            filename=meta.get("name", "gdrive_audio") + ".wav",
            data=wavbytes,
            content_type="audio/wav",
        )
        return audio_url, size, duration

    if is_yt_dlp_able_url(audio_url):
        wavdata, duration = download_youtube_to_wav(audio_url)
        wav_url = upload_file_from_bytes("yt_audio.wav", wavdata, "audio/wav")
        return wav_url, len(wavdata), duration

    r = requests.get(audio_url)
    raise_for_status(r, is_user_url=True)
    audio_bytes = r.content
    wavdata, size, duration = audio_bytes_to_wav(audio_bytes)
    # Providers download the returned url again, and we bill the duration measured
    # here, so only reuse a url whose contents the caller can't change in between.
    if wavdata is audio_bytes and is_gs_upload_url(audio_url):
        return audio_url, size, duration
    else:
        segments = furl(audio_url.strip("/")).path.segments or ["audio"]
        filename = segments[-1] + ".wav"
        wav_url = upload_file_from_bytes(filename, wavdata, "audio/wav")
        return wav_url, len(wavdata), duration


def audio_url_to_wav(audio_url: str) -> tuple[bytes, int, float]:
    """The audio as a wav, its size in bytes and its duration in seconds."""
    from daras_ai_v2.vector_search import is_yt_dlp_able_url

    if is_yt_dlp_able_url(audio_url):
        wavdata, duration = download_youtube_to_wav(audio_url)
        return wavdata, len(wavdata), duration

    if is_gdrive_url(furl(audio_url)):
        meta: dict[str, str] = gdrive_metadata(url_to_gdrive_file_id(furl(audio_url)))
        anybytes, _ = gdrive_download(
            furl(audio_url), meta.get("mimeType", "audio/wav")
        )
        return audio_bytes_to_wav(anybytes)

    r = requests.get(audio_url)
    raise_for_status(r, is_user_url=True)
    return audio_bytes_to_wav(r.content)


_yt_dlp_lock = multiprocessing.Semaphore(1)


def download_youtube_to_wav(youtube_url: str) -> tuple[bytes, float]:
    """The audio of a youtube video as a wav, and its duration in seconds."""
    with _yt_dlp_lock, tempfile.TemporaryDirectory() as tmpdir:
        infile = os.path.join(tmpdir, "infile")
        outfile = os.path.join(tmpdir, "outfile.wav")
        proxy_args = []
        if proxy := SCRAPING_PROXIES.get("https"):
            proxy_args += ["--proxy", proxy]
        if cert := get_scraping_proxy_cert_path():
            proxy_args += ["--client-certificate-key", cert]
        # run yt-dlp to download audio
        call_cmd(
            "yt-dlp", "-v",
            "--no-playlist",
            "--max-downloads", "1",
            "--format", "bestaudio/best",
            "--output", infile,
            *proxy_args,
            youtube_url,
            # ignore MaxDownloadsReached - https://github.com/ytdl-org/youtube-dl/blob/a452f9437c8a3048f75fc12f75bcfd3eed78430f/youtube_dl/__init__.py#L468
            ok_returncodes={101},
        )  # fmt:skip
        # convert audio to single channel wav
        ffmpeg("-i", infile, *FFMPEG_WAV_ARGS, outfile)
        # read wav file into memory
        with open(outfile, "rb") as f:
            wavdata = f.read()
        duration = wav_duration_seconds(outfile)
    return wavdata, duration


def audio_bytes_to_wav(audio_bytes: bytes) -> tuple[bytes, int, float]:
    """The audio as a wav, its size in bytes and its duration in seconds."""
    with tempfile.NamedTemporaryFile() as infile:
        infile.write(audio_bytes)
        infile.flush()

        if check_wav_audio_format(infile.name):
            # already a wav file
            size = os.path.getsize(infile.name)
            return audio_bytes, size, wav_duration_seconds(infile.name)

        with tempfile.NamedTemporaryFile(suffix=".wav") as outfile:
            # convert audio to single channel wav
            ffmpeg("-i", infile.name, *FFMPEG_WAV_ARGS, outfile.name)
            size = os.path.getsize(outfile.name)
            return outfile.read(), size, wav_duration_seconds(outfile.name)


def download_audio_within(wav_url: str, size: int, max_bytes: int) -> tuple[str, bytes]:
    """The filename and contents of the wav, as an mp3 if the wav is too big."""
    audio = download_audio(wav_url)
    # leave room for the rest of the request
    max_bytes -= 100_000
    if size <= max_bytes:
        return "audio.wav", audio

    with (
        tempfile.NamedTemporaryFile(suffix=".wav") as infile,
        tempfile.NamedTemporaryFile(suffix=".mp3") as outfile,
    ):
        infile.write(audio)
        infile.flush()
        ffmpeg("-i", infile.name, "-b:a", "48k", outfile.name)
        audio = outfile.read()
    if len(audio) > max_bytes:
        raise UserError("The audio is too long for this speech recognition model.")
    return "audio.mp3", audio


def download_audio(audio_url: str) -> bytes:
    r = requests.get(audio_url)
    raise_for_status(r, is_user_url=True)
    return r.content


def check_wav_audio_format(filename: str) -> bool:
    data = ffprobe(filename)
    return (
        len(data["streams"]) == 1
        and data["streams"][0]["codec_name"] == "pcm_s16le"
        and data["streams"][0]["channels"] == 1
        and data["streams"][0]["sample_rate"] == "16000"
    )


def wav_duration_seconds(filename: str) -> float:
    """The length of the audio in a local wav file. ffprobe reads it from the
    data chunk, so other chunks (e.g. metadata) don't count. ffprobe leaves out
    the duration of a wav with no audio."""
    return float(ffprobe(filename)["streams"][0].get("duration", 0))


def generate_vtt(chunks: list[AsrChunk]):
    vtt = "WEBVTT\n"
    subs = iterate_subtitles(chunks, always_include_hours=False, decimal_marker=".")
    for start, end, text in subs:
        vtt += f"{start} --> {end}\n{text}\n\n"
    return vtt


def generate_srt(chunks: list[AsrChunk]):
    srt = ""
    subs = iterate_subtitles(chunks, always_include_hours=True, decimal_marker=",")
    for i, (start, end, text) in enumerate(subs, start=1):
        srt += f"{i}\n{start} --> {end}\n{text}\n\n"
    return srt


def iterate_subtitles(
    chunks: list[AsrChunk], always_include_hours: bool, decimal_marker: str
):
    for chunk in chunks:
        segment_start = format_timestamp(
            chunk["timestamp"][0], always_include_hours, decimal_marker
        )
        segment_end = format_timestamp(
            chunk["timestamp"][1], always_include_hours, decimal_marker
        )
        segment_text = chunk["text"].strip().replace("-->", "->")
        yield segment_start, segment_end, segment_text


INFINITY_SECONDS = 99 * 3600 + 59 * 60 + 59  # 99:59:59 in seconds


def format_timestamp(
    seconds: float | None, always_include_hours: bool, decimal_marker: str
):
    if seconds is None:
        # treat None as end of time
        seconds = INFINITY_SECONDS
    assert seconds >= 0, "non-negative timestamp expected"
    milliseconds = round(seconds * 1000.0)

    hours = milliseconds // 3_600_000
    milliseconds -= hours * 3_600_000

    minutes = milliseconds // 60_000
    milliseconds -= minutes * 60_000

    seconds = milliseconds // 1_000
    milliseconds -= seconds * 1_000

    hours_marker = f"{hours:02d}:" if always_include_hours or hours > 0 else ""
    return (
        f"{hours_marker}{minutes:02d}:{seconds:02d}{decimal_marker}{milliseconds:03d}"
    )
