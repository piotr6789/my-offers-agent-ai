"""Minimal Telegram Bot API client used for notifications."""

import httpx

API_URL = "https://api.telegram.org/bot{token}/{method}"


class TelegramError(RuntimeError):
    pass


def _keyboard(buttons: list[list[tuple[str, str]]]) -> dict:
    return {
        "inline_keyboard": [
            [{"text": label, "callback_data": data} for label, data in row] for row in buttons
        ]
    }


class TelegramClient:
    def __init__(self, token: str, chat_id: str, timeout: float = 15.0) -> None:
        self._token = token
        self._chat_id = chat_id
        self._timeout = timeout
        self._http = httpx.Client(timeout=timeout)

    @property
    def chat_id(self) -> str:
        return self._chat_id

    def _call(self, method: str, payload: dict | None = None, timeout: float | None = None) -> dict:
        url = API_URL.format(token=self._token, method=method)
        try:
            resp = self._http.post(url, json=payload or {}, timeout=timeout or self._timeout)
        except httpx.HTTPError as exc:
            # Never include the URL: it contains the bot token.
            raise TelegramError(f"{method}: network error ({type(exc).__name__})") from None
        data = resp.json()
        if not data.get("ok"):
            raise TelegramError(f"{method}: {data.get('description', resp.status_code)}")
        return data["result"]

    def get_me(self) -> dict:
        return self._call("getMe")

    def send_message(
        self,
        text: str,
        *,
        silent: bool = False,
        buttons: list[list[tuple[str, str]]] | None = None,
        reply_to: int | None = None,
    ) -> int:
        """Send an HTML message to the owner's chat; returns the message id.

        buttons: rows of (label, callback_data) pairs rendered as inline keyboard.
        reply_to: message to quote; tapping the quote scrolls the chat to it.
        """
        payload: dict = {
            "chat_id": self._chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_notification": silent,
            "link_preview_options": {"is_disabled": True},
        }
        if buttons:
            payload["reply_markup"] = _keyboard(buttons)
        if reply_to is not None:
            payload["reply_parameters"] = {
                "message_id": reply_to,
                "allow_sending_without_reply": True,
            }
        return self._call("sendMessage", payload)["message_id"]

    def edit_text(
        self, message_id: int, text: str, buttons: list[list[tuple[str, str]]] | None = None
    ) -> None:
        """Replace a message's text; buttons must be passed again or they disappear."""
        payload: dict = {
            "chat_id": self._chat_id,
            "message_id": message_id,
            "text": text,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        }
        if buttons:
            payload["reply_markup"] = _keyboard(buttons)
        try:
            self._call("editMessageText", payload)
        except TelegramError as exc:
            if "not modified" not in str(exc):
                raise

    def edit_buttons(self, message_id: int, buttons: list[list[tuple[str, str]]]) -> None:
        try:
            self._call(
                "editMessageReplyMarkup",
                {
                    "chat_id": self._chat_id,
                    "message_id": message_id,
                    "reply_markup": _keyboard(buttons),
                },
            )
        except TelegramError as exc:
            # Double taps re-send the same keyboard; Telegram rejects that as an error.
            if "not modified" not in str(exc):
                raise

    def answer_callback(self, callback_id: str, text: str = "") -> None:
        self._call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text})

    def get_updates(self, offset: int | None, wait: int = 30) -> list[dict]:
        """Long-poll for new updates; returns after `wait` seconds at the latest."""
        payload = {"timeout": wait, "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            payload["offset"] = offset
        return self._call("getUpdates", payload, timeout=wait + 10)

    def close(self) -> None:
        self._http.close()
