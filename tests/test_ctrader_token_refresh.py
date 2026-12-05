from unittest import mock

import pytest

from common import ctrader_executor as E


class Reply:
    status_code = 200

    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


def refresh(stored, reply, stale):
    saved = []
    with mock.patch.object(E, "get_tokens", return_value=stored), \
            mock.patch.object(E, "save_tokens", lambda a, r: saved.append((a, r))), \
            mock.patch.object(E.httpx, "get", return_value=Reply(reply)) as get:
        out = E.refresh_shared_tokens("cid", "secret", stale)
    return out, saved, get.call_count


def test_refresh_rotates_both_tokens_in_db():
    out, saved, calls = refresh(("old", "r1"), {"accessToken": "new", "refreshToken": "r2"}, "old")
    assert (out, saved, calls) == ("new", [("new", "r2")], 1)


def test_token_already_refreshed_by_another_caller_is_reused():
    out, saved, calls = refresh(("new", "r2"), {}, "old")
    assert (out, saved, calls) == ("new", [], 0)


def test_missing_rotated_refresh_token_is_an_error():
    with pytest.raises(RuntimeError):
        refresh(("old", "r1"), {"accessToken": "new"}, "old")


def test_empty_db_is_an_error():
    with pytest.raises(RuntimeError):
        refresh(("", ""), {}, "old")
