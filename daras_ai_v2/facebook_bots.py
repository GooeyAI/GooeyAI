import requests
from furl import furl
from loguru import logger

from bots.models import BotIntegration, Conversation, Platform
from daras_ai.image_input import (
    get_mimetype_from_response,
    truncate_text_words,
    upload_file_from_bytes,
)
from daras_ai.text_format import markdown_to_wa
from daras_ai_v2 import settings
from daras_ai_v2.asr import (
    audio_bytes_to_wav,
)
from daras_ai_v2.bots import (
    BotInterface,
    ButtonIds,
    ButtonPressed,
    ReplyButton,
    link_whatsapp_sender_ids,
)
from daras_ai_v2.csv_lines import csv_decode_row, unicode_unescape
from daras_ai_v2.exceptions import UserError, raise_for_status
from daras_ai_v2.scraping_proxy import requests_scraping_kwargs
from daras_ai_v2.text_splitter import text_splitter

FB_API_VERSION = "v27.0"
FB_GRAPH_API = f"https://graph.facebook.com/{FB_API_VERSION}"
FB_OAUTH_DIALOG_URL = f"https://www.facebook.com/{FB_API_VERSION}/dialog/oauth"

WA_IMG_MAX_SIZE = 5 * 1024**2
WA_MSG_MAX_SIZE = 1024

# https://developers.facebook.com/docs/whatsapp/cloud-api/messages/interactive-reply-buttons-messages
WA_MAX_REPLY_BTNS = 3
WA_BTN_MAX_TITLE_LEN = 20
WA_BTN_MAX_ID_LEN = 256

# https://developers.facebook.com/docs/whatsapp/cloud-api/messages/interactive-list-messages
WA_LIST_MAX_ROWS = 10
WA_LIST_MAX_TITLE_LEN = 24
WA_LIST_MAX_DESC_LEN = 72
WA_LIST_MAX_ID_LEN = 200
WA_LIST_BTN_LABEL = "Options"


def get_wa_auth_header(access_token: str | None = None):
    return {"Authorization": f"Bearer {access_token or settings.WHATSAPP_ACCESS_TOKEN}"}


class WhatsappBot(BotInterface):
    platform = Platform.WHATSAPP
    recipient_bsuid: str | None = None

    def __init__(self, message: dict, metadata: dict):
        self.input_message = message
        self.user_msg_id = message["id"]
        self.bot_id = metadata["phone_number_id"]  # this is NOT the phone number
        user_phone_number = message.get("from")
        user_bsuid = message.get("from_user_id")
        self.user_id = user_phone_number or user_bsuid
        self.recipient_bsuid = None if user_phone_number else user_bsuid
        self.input_type = message["type"]

        user_lookup = {}
        if user_phone_number:
            user_lookup["wa_phone_number"] = "+" + user_phone_number
        if user_bsuid:
            user_lookup["wa_bsuid"] = user_bsuid
        if not user_lookup:
            raise ValueError("Missing WhatsApp sender")
        try:
            bi = self.lookup_bot_integration(
                bot_lookup=dict(wa_phone_number_id=self.bot_id),
                user_lookup=user_lookup,
            )
        except UserError as e:
            self.access_token = ""
            self._send_msg(text=e.message)
            raise
        else:
            self.access_token = bi.wa_business_access_token
        convo_lookup = link_whatsapp_sender_ids(
            Conversation.objects.filter(bot_integration=bi), user_lookup
        )
        self.convo = Conversation.objects.get_or_create(
            bot_integration=bi, **convo_lookup
        )[0]

        super().__init__()

    def get_input_text(self) -> str | None:
        try:
            return self.input_message["text"]["body"]
        except KeyError:
            pass
        try:
            return self.input_message[self.input_type]["caption"]
        except KeyError:
            pass

    def get_input_audio(self) -> str | None:
        try:
            media_id = self.input_message["audio"]["id"]
        except KeyError:
            try:
                media_id = self.input_message["video"]["id"]
            except KeyError:
                return None
        # download file from whatsapp
        data, mime_type = retrieve_wa_media_by_id(media_id, self.access_token)
        data = audio_bytes_to_wav(data)[0]
        mime_type = "audio/wav"
        # upload file to firebase
        return upload_file_from_bytes(
            filename=self.nice_filename(mime_type),
            data=data,
            content_type=mime_type,
        )

    def get_input_images(self) -> list[str] | None:
        try:
            media_id = self.input_message["image"]["id"]
        except KeyError:
            return None
        return [self._download_wa_media(media_id)]

    def get_input_documents(self) -> list[str] | None:
        try:
            media_id = self.input_message["document"]["id"]
        except KeyError:
            return None
        return [self._download_wa_media(media_id)]

    def _download_wa_media(self, media_id: str) -> str:
        # download file from whatsapp
        data, mime_type = retrieve_wa_media_by_id(media_id, self.access_token)
        # upload file to firebase
        return upload_file_from_bytes(
            filename=self.nice_filename(mime_type),
            data=data,
            content_type=mime_type,
        )

    def get_interactive_msg_info(self) -> ButtonPressed:
        interactive = self.input_message["interactive"]
        reply = interactive[interactive["type"]]
        return ButtonPressed(
            button_id=reply["id"],
            button_title=reply.get("title"),
            context_msg_id=self.input_message["context"]["id"],
        )

    def get_location_info(self) -> dict | None:
        try:
            return self.input_message["location"]
        except KeyError:
            return None

    def _send_msg(
        self,
        *,
        text: str | None = None,
        audio: list[str] | None = None,
        video: list[str] | None = None,
        buttons: list[ReplyButton] | None = None,
        documents: list[str] | None = None,
        update_msg_id: str | None = None,
    ) -> str | None:
        msg_id = self.send_msg_to(
            bot_number=self.bot_id,
            user_number=None if self.recipient_bsuid else self.user_id,
            recipient_bsuid=self.recipient_bsuid,
            text=text,
            audio=audio,
            video=video,
            documents=documents,
            buttons=buttons,
            access_token=self.access_token,
            reply_to_message_id=self.reply_to_msg_id,
        )
        if text or audio or video or documents:
            # only the first reply chunk quotes
            self.reply_to_msg_id = None
        return msg_id

    def mark_read(self):
        wa_mark_read(
            bot_number=self.bot_id,
            message_id=self.user_msg_id,
            access_token=self.access_token,
        )

    @classmethod
    def send_msg_to(
        cls,
        *,
        text: str | None = None,
        audio: list[str] | None = None,
        video: list[str] | None = None,
        documents: list[str] | None = None,
        buttons: list[ReplyButton] | None = None,
        ## whatsapp specific
        bot_number: str,
        user_number: str | None = None,
        recipient_bsuid: str | None = None,
        access_token: str | None = None,
        reply_to_message_id: str | None = None,
    ) -> str | None:
        video = video or []
        images = []
        if text:
            text, media_urls = markdown_to_wa(text)

            for url in media_urls:
                mimetype = _get_media_mimetype(url)
                if mimetype.startswith("video/"):
                    video.append(url)
                elif mimetype.startswith("image/"):
                    images.append(url)

        # split text into chunks if too long
        if text and len(text) > WA_MSG_MAX_SIZE:
            splits = text_splitter(
                text, chunk_size=WA_MSG_MAX_SIZE, length_function=len
            )
            # preserve last chunk for later
            text = splits[-1].text
            # send all but last chunk
            send_wa_msgs_raw(
                bot_number=bot_number,
                user_number=user_number,
                recipient_bsuid=recipient_bsuid,
                messages=[
                    # simple text msg
                    {
                        "type": "text",
                        "text": {
                            "body": doc.text,
                            "preview_url": True,
                        },
                    }
                    for doc in splits[:-1]
                ],
                access_token=access_token,
                reply_to_message_id=reply_to_message_id,
            )
            reply_to_message_id = None

        if buttons:
            # interactive text msg
            messages = _build_msg_buttons(buttons, text)
        elif text:
            # plain text msg
            messages = [
                {
                    "type": "text",
                    "text": {
                        "body": _wa_body_text(text),
                        "preview_url": True,
                    },
                },
            ]
        else:
            messages = []

        # see https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages
        if video:
            # video msg at the start
            messages = [
                {
                    "type": "video",
                    "video": {"link": url},
                }
                for url in video
            ] + messages
        # video already has audio, so skip audio if video is present
        elif audio:
            # audio msg at the end
            messages += [
                {
                    "type": "audio",
                    "audio": {"link": url},
                }
                for url in audio
            ]
        if documents:
            messages = [
                # document msg at the start
                {
                    "type": "document",
                    "document": {
                        "link": link,
                        "filename": furl(link).path.segments[-1],
                    },
                }
                for link in documents
            ] + messages
        if images:
            # image msg at the end
            messages += [
                {
                    "type": "image",
                    "image": {"link": wa_img_convert(img_url)},
                }
                for img_url in images
            ]

        return send_wa_msgs_raw(
            bot_number=bot_number,
            user_number=user_number,
            recipient_bsuid=recipient_bsuid,
            messages=messages,
            access_token=access_token,
            reply_to_message_id=reply_to_message_id,
        )


def retrieve_wa_media_by_id(
    media_id: str, access_token: str | None = None
) -> (bytes, str):
    # get media info
    r1 = requests.get(
        f"{FB_GRAPH_API}/{media_id}",
        headers=get_wa_auth_header(access_token),
    )
    raise_for_status(r1)
    media_info = r1.json()
    # download media
    r2 = requests.get(
        media_info["url"],
        headers=get_wa_auth_header(access_token),
    )
    raise_for_status(r2)
    content = r2.content
    # return content and mime type
    return content, media_info["mime_type"]


def _get_media_mimetype(url: str) -> str:
    try:
        kwargs = requests_scraping_kwargs() | dict(
            timeout=settings.EXTERNAL_REQUEST_TIMEOUT_SEC
        )
        r = requests.head(url, **kwargs)
        if r.status_code == 405:
            r = requests.get(url, **kwargs, stream=True)
            r.close()
        raise_for_status(r)
        return get_mimetype_from_response(r)
    except requests.RequestException as e:
        logger.warning(f"ignore error while retrieving mimetype of {url}: {e}")
        return ""


def _build_msg_buttons(
    buttons: list[ReplyButton],
    text: str | None = None,
    *,
    max_title_len: int = WA_BTN_MAX_TITLE_LEN,
    max_id_len: int = WA_BTN_MAX_ID_LEN,
) -> list[dict]:
    ret = []
    button_group = []
    menu_rows = []
    for button in buttons:
        if any("send_location" in action for action in csv_decode_row(button["id"])):
            ret.append(_build_interactive_location_msg(text))
        elif not button.get("title"):
            # skip button and only send the text
            ret.append(
                {
                    "type": "text",
                    "text": {
                        "body": _wa_body_text(text),
                        "preview_url": True,
                    },
                }
            )
        elif button.get("menu"):
            menu_rows.append(button)
            continue
        else:
            button_group.append(button)
            continue
        # dont repeat text in subsequent messages
        text = "\u200b"

    for idx in range(0, len(button_group), WA_MAX_REPLY_BTNS):
        ret.append(
            _build_interactive_button_msg(
                button_group[idx : idx + WA_MAX_REPLY_BTNS],
                text,
                max_title_len,
                max_id_len,
            )
        )
        text = "\u200b"
    for idx in range(0, len(menu_rows), WA_LIST_MAX_ROWS):
        ret.append(
            _build_interactive_list_msg(menu_rows[idx : idx + WA_LIST_MAX_ROWS], text)
        )
        text = "\u200b"
    return ret


def _build_interactive_location_msg(text: str | None) -> dict:
    return {
        "type": "interactive",
        "interactive": {
            "type": "location_request_message",
            "action": {"name": "send_location"},
            "body": {"text": _wa_body_text(text)},
        },
    }


def _build_interactive_button_msg(
    buttons: list[ReplyButton],
    text: str | None,
    max_title_len: int,
    max_id_len: int,
) -> dict:
    buttons_wa = [
        {
            "type": "reply",
            "reply": {
                "id": truncate_text_words(btn["id"], max_id_len),
                "title": truncate_text_words(btn["title"], max_title_len),
            },
        }
        for btn in buttons
    ]
    interactive_message = {
        "type": "interactive",
        "interactive": {
            "type": "button",
            "action": {"buttons": buttons_wa},
            "body": {"text": _wa_body_text(text)},
        },
    }
    return interactive_message


def _build_interactive_list_msg(
    buttons: list[ReplyButton],
    text: str | None,
) -> dict:
    # rows are grouped into sections by the <label> around their <select>
    sections = []
    for btn in buttons:
        row = _build_list_row(btn)
        section_title = btn.get("section") or ""
        if sections and sections[-1]["title"] == section_title:
            sections[-1]["rows"].append(row)
        else:
            sections.append({"title": section_title, "rows": [row]})
    button_label = _list_menu_label(sections)
    if len(sections) == 1:
        sections[0].pop("title")
    else:
        # whatsapp requires a title on every section when there's more than one
        for section in sections:
            section["title"] = truncate_text_words(
                section["title"] or WA_LIST_BTN_LABEL, WA_LIST_MAX_TITLE_LEN
            )
    return {
        "type": "interactive",
        "interactive": {
            "type": "list",
            "action": {
                "button": truncate_text_words(
                    button_label or WA_LIST_BTN_LABEL, WA_BTN_MAX_TITLE_LEN
                ),
                "sections": sections,
            },
            "body": {"text": _wa_body_text(text)},
        },
    }


def _build_list_row(btn: ReplyButton) -> dict:
    """
    A list row, cut to whatsapp's limits. A title too long for the row is shown
    in full as the description, unless the button has its own description.
    """
    title = btn["title"]
    row = {
        # unescape first, so non-latin values aren't cut short by their escapes
        "id": truncate_text_words(unicode_unescape(btn["id"]), WA_LIST_MAX_ID_LEN),
        "title": truncate_text_words(title, WA_LIST_MAX_TITLE_LEN),
    }
    description = btn.get("description") or (
        title if len(title) > WA_LIST_MAX_TITLE_LEN else ""
    )
    if description:
        row["description"] = truncate_text_words(description, WA_LIST_MAX_DESC_LEN)
    return row


def _list_menu_label(sections: list[dict]) -> str:
    """
    The text on the button that opens the list:
    - only feedback rows: the feedback section's title ("Feedback")
    - the bot's first <label> (the feedback section doesn't count)
    - no <label> from the bot: WA_LIST_BTN_LABEL
    """
    bot_sections = []
    for section in sections:
        # feedback rows always get a section of their own
        row_id = section["rows"][0]["id"]
        if row_id in {ButtonIds.feedback_thumbs_up, ButtonIds.feedback_thumbs_down}:
            continue
        bot_sections.append(section)
    if not bot_sections:
        return sections[0]["title"]
    labels = [s["title"] for s in bot_sections if s["title"]]
    if labels:
        return labels[0]
    return WA_LIST_BTN_LABEL


def _wa_body_text(text: str | None) -> str:
    if text and text.strip():
        return text
    return "\u200b"


def send_wa_msgs_raw(
    *,
    bot_number,
    user_number: str | None = None,
    recipient_bsuid: str | None = None,
    messages: list,
    access_token: str | None = None,
    reply_to_message_id: str | None = None,
) -> str | None:
    if bool(user_number) == bool(recipient_bsuid):
        raise ValueError("Expected exactly one WhatsApp recipient")
    if recipient_bsuid:
        address = {"recipient": recipient_bsuid}
    else:
        address = {"to": user_number}
    msg_id = None
    buttons_msg_id = None
    for msg in messages:
        print(f"send_wa_msgs_raw: {msg=}")
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            **address,
            **msg,
        }
        # quote only the first chunk, never a button-only carrier
        is_button_only = (
            msg.get("interactive", {}).get("body", {}).get("text") == "\u200b"
        )
        if reply_to_message_id and not is_button_only:
            payload["context"] = {"message_id": reply_to_message_id}
            reply_to_message_id = None
        r = requests.post(
            f"{FB_GRAPH_API}/{bot_number}/messages",
            headers=get_wa_auth_header(access_token),
            json=payload,
        )
        confirmation = r.json()
        print("send_wa_msgs_raw:", r.status_code, confirmation)
        raise_for_status(r)
        try:
            msg_id = confirmation["messages"][0]["id"]
        except (KeyError, IndexError):
            continue
        if msg.get("type") == "interactive":
            buttons_msg_id = msg_id
    # a button press quotes the message that carries the buttons, and audio /
    # images are sent after it, so that's the id to record for the bot's reply
    return buttons_msg_id or msg_id


def wa_mark_read(bot_number: str, message_id: str, access_token: str | None = None):
    r = requests.post(
        f"{FB_GRAPH_API}/{bot_number}/messages",
        headers=get_wa_auth_header(access_token),
        json={
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": message_id,
            "typing_indicator": {"type": "text"},
        },
    )
    print("wa_typing_indicator:", r.status_code, r.json())


def block_wa_number(
    bot_number_id: str, user_number: str, access_token: str | None = None
):
    r = requests.post(
        f"{FB_GRAPH_API}/{bot_number_id}/block_users",
        headers=get_wa_auth_header(access_token),
        json={
            "messaging_product": "whatsapp",
            "block_users": [{"user": user_number}],
        },
    )
    print("block_wa_number:", r.status_code, r.json())


def unblock_wa_number(
    bot_number_id: str, user_number: str, access_token: str | None = None
):
    r = requests.delete(
        f"{FB_GRAPH_API}/{bot_number_id}/block_users",
        headers=get_wa_auth_header(access_token),
        json={
            "messaging_product": "whatsapp",
            "block_users": [{"user": user_number}],
        },
    )
    print("unblock_wa_number:", r.status_code, r.json())


class FacebookBot(BotInterface):
    def __init__(self, object_name: str, messaging: dict):
        if object_name == "instagram":
            self.platform = Platform.INSTAGRAM
        else:
            self.platform = Platform.FACEBOOK

        self.input_message = messaging["message"]

        if "text" in self.input_message:
            self.input_type = "text"
        elif "attachments" in self.input_message:
            self.input_type = self.input_message["attachments"][0]["type"]
        else:
            self.input_type = "unknown"

        self.user_id = messaging["sender"]["id"]
        recipient_id = messaging["recipient"]["id"]
        if self.platform == Platform.INSTAGRAM:
            bi = BotIntegration.objects.get(ig_account_id=recipient_id)
            self.convo = Conversation.objects.get_or_create(
                bot_integration=bi,
                fb_page_id=self.user_id,
            )[0]
        else:
            bi = BotIntegration.objects.get(fb_page_id=recipient_id)
            self.convo = Conversation.objects.get_or_create(
                bot_integration=bi,
                fb_page_id=self.user_id,
                ig_account_id=self.user_id,
            )[0]
        super().__init__()
        self.bot_id = bi.fb_page_id

        self._access_token = bi.fb_page_access_token

    def _send_msg(
        self,
        *,
        text: str | None = None,
        audio: list[str] | None = None,
        video: list[str] | None = None,
        buttons: list[ReplyButton] | None = None,
        documents: list[str] | None = None,
        update_msg_id: str | None = None,
    ) -> str | None:
        text = text or "\u200b"  # handle empty text with zero-width space
        return send_fb_msg(
            access_token=self._access_token,
            bot_id=self.bot_id,
            user_id=self.user_id,
            text=text,
            audio=audio,
            video=video,
        )

    def mark_read(self):
        if self.platform == Platform.INSTAGRAM:
            # instagram doesn't support read receipts :(
            return
        send_fb_msgs_raw(
            access_token=self._access_token,
            page_id=self.bot_id,
            recipient_id=self.user_id,
            messages=[
                {"sender_action": "mark_seen"},
                {"sender_action": "typing_on"},
            ],
        )

    def get_input_text(self) -> str | None:
        return self.input_message.get("text")

    def get_input_audio(self) -> str | None:
        url = (
            self.input_message.get("attachments", [{}])[0].get("payload", {}).get("url")
        )
        if not url:
            return None
        # downlad file from facebook
        r = requests.get(url)
        raise_for_status(r)
        # ensure file is audio/video
        mime_type = get_mimetype_from_response(r)
        assert "audio/" in mime_type or "video/" in mime_type, (
            f"Invalid mime type {mime_type} for {url}"
        )
        # convert to wav
        data = audio_bytes_to_wav(r.content)[0]
        mime_type = "audio/wav"
        # upload file to firebase
        audio_url = upload_file_from_bytes(
            filename=self.nice_filename(mime_type),
            data=data,
            content_type=mime_type,
        )
        return audio_url


def send_fb_msg(
    *,
    access_token: str,
    bot_id: str,
    user_id: str,
    text: str | None = None,
    audio: list[str] | None = None,
    video: list[str] | None = None,
):
    messages = []
    if text:
        messages.append(
            {
                "messaging_type": "RESPONSE",
                "message": {"text": text},
            },
        )
    # either audio or video should be sent, not both
    if video:
        messages += [
            {
                "messaging_type": "RESPONSE",
                "message": {
                    "attachment": {"type": "video", "payload": {"url": url}},
                },
            }
            for url in video
        ]
    elif audio:
        messages += [
            {
                "messaging_type": "RESPONSE",
                "message": {
                    "attachment": {"type": "audio", "payload": {"url": url}},
                },
            }
            for url in audio
        ]
    # send the response to the user
    send_fb_msgs_raw(
        page_id=bot_id,
        access_token=access_token,
        recipient_id=user_id,
        messages=messages,
    )


def send_fb_msgs_raw(
    *,
    page_id: str,
    access_token: str,
    recipient_id: str,
    messages: list,
):
    for data in messages:
        r = requests.post(
            f"{FB_GRAPH_API}/{page_id}/messages",
            json={
                "access_token": access_token,
                "recipient": {"id": recipient_id},
                **data,
            },
        )
        print("send_fb_msgs_raw:", r.status_code, r.json())


def wa_img_convert(f_url: str) -> str:
    from wand.image import Image

    from daras_ai_v2.vector_search import (
        doc_url_to_file_metadata,
        download_content_bytes,
    )

    # check for mime type and size from metadata because whatsapp allows max 5MB png/jpeg
    # https://developers.facebook.com/docs/whatsapp/cloud-api/reference/media/#image
    metadata = doc_url_to_file_metadata(f_url)
    if (
        metadata.mime_type in {"image/png", "image/jpeg"}
        or metadata.total_bytes < WA_IMG_MAX_SIZE
    ):
        return f_url
    else:
        f_bytes, mime_type = download_content_bytes(
            f_url=f_url,
            mime_type=metadata.mime_type,
            export_links=metadata.export_links,
        )
        with Image(blob=f_bytes) as img:
            if len(f_bytes) > WA_IMG_MAX_SIZE:
                img.options["jpeg:extent"] = "5MB"
            f_bytes = img.make_blob(format="jpeg")
        return upload_file_from_bytes(metadata.name + ".jpeg", f_bytes, "image/jpeg")
