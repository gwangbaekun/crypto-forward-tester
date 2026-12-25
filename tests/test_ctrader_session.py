import datetime as dt
import threading

import pytest

from features.strategy.nas100_cellophane_data import ctrader_feed as F

BAR = F.BAR
T0 = 1_797_000_000 - 1_797_000_000 % BAR


def row(start):
    return (start, 1.0, 2.0, 0.5, 1.5, 10)


class FakeSession(F.Session):
    def __init__(self, limit):
        self.account_id = 1
        self.is_live = False
        self.limit = limit
        self.job_lock = threading.Lock()
        self.fill_lock = threading.Lock()
        self.ready = threading.Event()
        self.failure = None
        self.job = None
        self.sent = {}
        self.subscribed = set()
        self.rows = {}
        self.since = {}
        self.calls = []

    def run(self, job, timeout):
        self.calls.append(job["kind"])
        return job["rows"]


@pytest.fixture
def jobs(monkeypatch):
    monkeypatch.setattr(F, "subscribe_job", lambda account_id, sid: {"kind": "subscribe", "rows": True})
    monkeypatch.setattr(F, "bars_job", lambda account_id, sid, a, b: {"kind": ("bars", a, b),
                                                                    "rows": [row(t) for t in range(a, b, BAR)]})


def test_second_read_sends_nothing(jobs):
    s = FakeSession(10)
    first = s.bars(7, T0, T0 + 3 * BAR, 1.0)
    assert [r[0] for r in first] == [T0, T0 + BAR, T0 + 2 * BAR]
    assert s.calls == ["subscribe", ("bars", T0, T0 + 3 * BAR)]
    s.rows[7][T0 + 3 * BAR] = row(T0 + 3 * BAR)
    second = s.bars(7, T0 + BAR, T0 + 4 * BAR, 1.0)
    assert [r[0] for r in second] == [T0 + BAR, T0 + 2 * BAR, T0 + 3 * BAR]
    assert len(s.calls) == 2


def test_forming_bar_is_left_out(jobs):
    s = FakeSession(10)
    s.bars(7, T0, T0 + 2 * BAR, 1.0)
    s.rows[7][T0 + 2 * BAR] = row(T0 + 2 * BAR)
    out = s.bars(7, T0, T0 + 2 * BAR, 1.0)
    assert [r[0] for r in out] == [T0, T0 + BAR]


def test_earlier_start_fetches_only_the_missing_part(jobs):
    s = FakeSession(10)
    s.bars(7, T0, T0 + 2 * BAR, 1.0)
    s.bars(7, T0 - 2 * BAR, T0 + 2 * BAR, 1.0)
    assert s.calls[2] == ("bars", T0 - 2 * BAR, T0)
    assert len(s.calls) == 3


def test_reconnect_subscribes_again_and_fills_from_the_last_bar(jobs):
    s = FakeSession(10)
    s.bars(7, T0, T0 + 2 * BAR, 1.0)
    s.subscribed = set()
    s.bars(7, T0, T0 + 6 * BAR, 1.0)
    assert s.calls[2:] == ["subscribe", ("bars", T0 + BAR, T0 + 6 * BAR)]


def test_a_bar_that_arrives_with_the_subscription_does_not_skip_history(jobs):
    s = FakeSession(10)
    plain = s.run

    def run(job, timeout):
        if job["kind"] == "subscribe":
            s.rows[7][T0 + 2 * BAR] = row(T0 + 2 * BAR)
        return plain(job, timeout)

    s.run = run
    out = s.bars(7, T0, T0 + 3 * BAR, 1.0)
    assert s.calls == ["subscribe", ("bars", T0, T0 + 3 * BAR)]
    assert [r[0] for r in out] == [T0, T0 + BAR, T0 + 2 * BAR]


def test_request_budget_stops_sending():
    s = FakeSession(2)
    s.count()
    s.count()
    with pytest.raises(F.RequestBudget):
        s.count()
    assert s.sent == {dt.datetime.now(dt.timezone.utc).date(): 2}


class Sent:
    def addErrback(self, fn):
        return self


class FakeReactor:
    running = True

    def callFromThread(self, fn, *args):
        fn(*args)


class FakeClient:
    def __init__(self, session, disabled):
        self.session = session
        self.disabled = disabled
        self.requests = []

    def reply(self, req):
        from ctrader_open_api.messages import OpenApiMessages_pb2 as M

        name = type(req).__name__
        if name == "ProtoOAApplicationAuthReq":
            return M.ProtoOAApplicationAuthRes()
        if name == "ProtoOAAccountAuthReq":
            if self.disabled:
                return M.ProtoOAErrorRes(errorCode="RET_ACCOUNT_DISABLED", description="Authentication failed")
            return M.ProtoOAAccountAuthRes(ctidTraderAccountId=1)
        if name == "ProtoOASubscribeSpotsReq":
            return M.ProtoOASubscribeSpotsRes(ctidTraderAccountId=1)
        if name == "ProtoOASubscribeLiveTrendbarReq":
            return M.ProtoOASubscribeLiveTrendbarRes(ctidTraderAccountId=1)
        if name == "ProtoOAGetTrendbarsReq":
            res = M.ProtoOAGetTrendbarsRes(ctidTraderAccountId=1, period=req.period, symbolId=req.symbolId)
            for t in range(req.fromTimestamp // 1000, req.toTimestamp // 1000, BAR):
                res.trendbar.add(volume=1, low=100000, deltaOpen=1, deltaHigh=2, deltaClose=1, utcTimestampInMinutes=t // 60)
            return res
        raise AssertionError(name)

    def send(self, req):
        self.requests.append(type(req).__name__)
        self.session.on_message(self, self.reply(req))
        return Sent()


def wired(monkeypatch, disabled):
    import ctrader_open_api
    from common import ctrader_account_loader, ctrader_executor, ctrader_token_store

    monkeypatch.setenv("CTRADER_CLIENT_ID", "id")
    monkeypatch.setenv("CTRADER_CLIENT_SECRET", "secret")
    monkeypatch.setattr(ctrader_account_loader, "request_limit", lambda: 1500)
    monkeypatch.setattr(ctrader_executor, "_ensure_reactor", lambda: FakeReactor())
    monkeypatch.setattr(ctrader_token_store, "get_tokens", lambda: ("token", "refresh"))
    monkeypatch.setattr(ctrader_open_api.Protobuf, "extract", staticmethod(lambda message: message))
    s = F.Session(1, False)
    s.client = FakeClient(s, disabled)
    s.on_connected(s.client)
    return s


def test_one_connection_serves_every_read(monkeypatch):
    from ctrader_open_api.messages import OpenApiMessages_pb2 as M

    s = wired(monkeypatch, False)
    day = 86400
    end = T0 - T0 % day + 2 * day
    first = s.bars(7, end - 2 * day, end, 1.0)
    assert len(first) == 2 * day // BAR
    assert s.client.requests == ["ProtoOAApplicationAuthReq", "ProtoOAAccountAuthReq", "ProtoOASubscribeSpotsReq",
                                 "ProtoOASubscribeLiveTrendbarReq", "ProtoOAGetTrendbarsReq", "ProtoOAGetTrendbarsReq"]
    event = M.ProtoOASpotEvent(ctidTraderAccountId=1, symbolId=7)
    event.trendbar.add(volume=1, low=200000, deltaOpen=0, deltaHigh=5, deltaClose=3, utcTimestampInMinutes=end // 60)
    s.on_message(s.client, event)
    for n in range(1, 289):
        s.bars(7, end - 2 * day, end + BAR, 1.0)
    last = s.bars(7, end - 2 * day, end + BAR, 1.0)[-1]
    assert last == (end, 2.0, 2.00005, 2.0, 2.00003, 1)
    assert len(s.client.requests) == 6
    assert sum(s.sent.values()) == 6


def test_disabled_account_is_not_asked_again_at_once(monkeypatch):
    s = wired(monkeypatch, True)
    for n in range(5):
        with pytest.raises(RuntimeError, match="RET_ACCOUNT_DISABLED"):
            s.bars(7, T0, T0 + BAR, 1.0)
    assert s.client.requests == ["ProtoOAApplicationAuthReq", "ProtoOAAccountAuthReq"]
