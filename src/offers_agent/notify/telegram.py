"""Minimal Telegram Bot API client used for notifications."""

import httpx

API_URL = "https://api.telegram.org/bot{token}/{method}"


class TelegramError(RuntimeError):
    pass


class TelegramClient:
    def __init__(self, token: str, chat_id: str, timeout: float = 15.0) -> None:
        self._token = token
        self._chat_id = chat_id
        self._http = httpx.Client(timeout=timeout)

    def _call(self, method: str, payload: dict | None = None) -> dict:
        url = API_URL.format(token=self._token, method=method)
        try:
            resp = self._http.post(url, json=payload or {})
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
    ) -> int:
        """Send an HTML message to the owner's chat; returns the message id.

        buttons: rows of (label, callback_data) pairs rendered as inline keyboard.
        """
        payload: dict = {
            "chat_id": self._chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_notification": silent,
            "link_preview_options": {"is_disabled": True},
        }
        if buttons:
            payload["reply_markup"] = {
                "inline_keyboard": [
                    [{"text": label, "callback_data": data} for label, data in row]
                    for row in buttons
                ]
            }
        return self._call("sendMessage", payload)["message_id"]

    def close(self) -> None:
        self._http.close()
