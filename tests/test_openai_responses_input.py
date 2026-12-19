from daras_ai_v2.language_model import chat_completion_msg_to_responses_input_msg


def test_media_parts_use_the_responses_api_format():
    msg = {
        "role": "user",
        "content": [
            {"type": "image_url", "image_url": {"url": "https://example.com/a.png"}},
            {
                "type": "input_audio",
                "input_audio": {"data": "UklGRg==", "format": "wav"},
            },
            {"type": "text", "text": "What is this?"},
        ],
    }

    assert chat_completion_msg_to_responses_input_msg(msg) == [
        {
            "role": "user",
            "content": [
                {"type": "input_image", "image_url": "https://example.com/a.png"},
                {
                    "type": "input_audio",
                    "audio_url": "data:audio/wav;base64,UklGRg==",
                },
                {"type": "input_text", "text": "What is this?"},
            ],
        }
    ]
    # the saved prompt must keep the chat completions format
    assert msg["content"][1]["input_audio"] == {"data": "UklGRg==", "format": "wav"}
