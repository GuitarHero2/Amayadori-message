"""Tests for mocked Gmail connector history.list incremental sync and 404 history expiry."""

from __future__ import annotations

import base64
from email.message import EmailMessage

from amayadori_messages.connectors.gmail import GmailConnector


class _FakeReq:
    def __init__(self, payload=None, exc=None):
        self._payload = payload
        self._exc = exc

    def execute(self):
        if self._exc:
            raise self._exc
        return self._payload


class _FakeResp:
    def __init__(self, status: int):
        self.status = status


class _FakeHttpError(Exception):
    def __init__(self, status: int):
        super().__init__(f"HTTP {status}")
        self.resp = _FakeResp(status)
        self.content = b""


class _FakeGmailService:
    def __init__(self, *, expired_history: bool = False):
        self.expired_history = expired_history
        m = EmailMessage()
        m["Subject"] = "New Mail"
        m["From"] = "alice@example.com"
        m["To"] = "me@gmail.com"
        m["Message-ID"] = "<new1@example.com>"
        m.set_content("Hello world!")
        self.raw_b64 = base64.urlsafe_b64encode(m.as_bytes()).decode("ascii")

    def users(self):
        return self

    def getProfile(self, userId="me"):
        return _FakeReq({"historyId": "200", "messagesTotal": 42})

    def history(self):
        return self

    def list(self, **kwargs):
        if "startHistoryId" in kwargs:
            if self.expired_history:
                return _FakeReq(exc=_FakeHttpError(404))
            return _FakeReq({
                "historyId": "150",
                "history": [
                    {"messagesAdded": [{"message": {"id": "new1"}}]},
                    {"labelsAdded": [{"message": {"id": "old1"}}]},
                ],
            })
        return _FakeReq({"messages": [{"id": "new1"}], "nextPageToken": None})

    def messages(self):
        return self

    def get(self, userId="me", id="", format="full"):
        if format == "minimal":
            return _FakeReq({"id": id, "labelIds": ["INBOX", "STARRED"]})
        return _FakeReq({
            "id": id,
            "threadId": "th1",
            "labelIds": ["INBOX"],
            "snippet": "Hello world!",
            "raw": self.raw_b64,
        })


def test_gmail_incremental_sync_and_labels() -> None:
    conn = GmailConnector(service_factory=lambda _acc: _FakeGmailService(expired_history=False))
    res = conn.sync_incremental(account={"id": "a1", "history_id": "100"}, existing_ids={"old1"})
    assert res.new_history_id == "150"
    assert not res.history_expired
    assert len(res.new_messages) == 1 and res.new_messages[0].provider_message_id == "new1"
    assert len(res.label_updates) == 1 and res.label_updates[0].gmail_labels == ["INBOX", "STARRED"]


def test_gmail_history_404_marks_expired() -> None:
    conn = GmailConnector(service_factory=lambda _acc: _FakeGmailService(expired_history=True))
    res = conn.sync_incremental(account={"id": "a1", "history_id": "50"}, existing_ids=set())
    assert res.history_expired is True
    assert res.new_history_id == "200"
    assert res.total_messages_estimate == 42
