from __future__ import annotations

import concurrent.futures
import datetime as dt
import difflib
import functools
import os
import threading
import time

BAR = 300
CHUNK = 86400
PRICE_SCALE = 1e5
SYMBOL_TIMEOUT = 60.0
AUTH_RETRY_SECONDS = 900.0
READY_POLL_SECONDS = 0.2
REPORT_EVERY = 100
TOKEN_ERRORS = {"CH_ACCESS_TOKEN_INVALID", "OA_AUTH_TOKEN_EXPIRED", "ACCESS_DENIED"}
SESSIONS = {}
SESSIONS_LOCK = threading.Lock()


class TokenError(RuntimeError):
    pass


class RequestBudget(RuntimeError):
    pass


def chunks(from_s, to_s):
    out = [(a, min(a + CHUNK, to_s)) for a in range(from_s, to_s, CHUNK)]
    return out


def decode(bar):
    low = bar.low / PRICE_SCALE
    out = (bar.utcTimestampInMinutes * 60, low + bar.deltaOpen / PRICE_SCALE, low + bar.deltaHigh / PRICE_SCALE, low,
           low + bar.deltaClose / PRICE_SCALE, bar.volume)
    return out


def symbol_job(account_id, symbol_name):
    from ctrader_open_api.messages.OpenApiMessages_pb2 import ProtoOASymbolsListReq, ProtoOASymbolsListRes

    def start(send, finish):
        send(ProtoOASymbolsListReq(ctidTraderAccountId=account_id))

    def receive(payload, send, finish):
        hits = [{"symbol_id": s.symbolId, "quote_asset_id": s.quoteAssetId} for s in payload.symbol
                if s.symbolName == symbol_name]
        if len(hits) != 1:
            near = difflib.get_close_matches(symbol_name, [s.symbolName for s in payload.symbol], 8, 0.4)
            finish(error=ValueError(f"{symbol_name} 가 계좌 {account_id} 에 {len(hits)}개 있다. 비슷한 이름: {near}"))
            return
        finish(value=hits[0])

    out = {"start": start, "reply": ProtoOASymbolsListRes, "receive": receive}
    return out


def names_job(account_id):
    from ctrader_open_api.messages.OpenApiMessages_pb2 import ProtoOASymbolsListReq, ProtoOASymbolsListRes

    def start(send, finish):
        send(ProtoOASymbolsListReq(ctidTraderAccountId=account_id))

    def receive(payload, send, finish):
        names = frozenset(s.symbolName for s in payload.symbol)
        finish(value=names)

    out = {"start": start, "reply": ProtoOASymbolsListRes, "receive": receive}
    return out


def bars_job(account_id, symbol_id, from_s, to_s):
    from ctrader_open_api.messages.OpenApiMessages_pb2 import ProtoOAGetTrendbarsReq, ProtoOAGetTrendbarsRes
    from ctrader_open_api.messages.OpenApiModelMessages_pb2 import ProtoOATrendbarPeriod

    todo = chunks(from_s, to_s)
    rows = {}

    def start(send, finish):
        if not todo:
            finish(value=[rows[t] for t in sorted(rows)])
            return
        a, b = todo.pop(0)
        req = ProtoOAGetTrendbarsReq(ctidTraderAccountId=account_id, symbolId=symbol_id,
                                     period=ProtoOATrendbarPeriod.Value("M5"), fromTimestamp=a * 1000,
                                     toTimestamp=b * 1000)
        send(req)

    def receive(payload, send, finish):
        for bar in payload.trendbar:
            row = decode(bar)
            rows[row[0]] = row
        start(send, finish)

    out = {"start": start, "reply": ProtoOAGetTrendbarsRes, "receive": receive}
    return out


def subscribe_job(account_id, symbol_id):
    from ctrader_open_api.messages.OpenApiMessages_pb2 import (
        ProtoOASubscribeLiveTrendbarReq, ProtoOASubscribeLiveTrendbarRes, ProtoOASubscribeSpotsReq, ProtoOASubscribeSpotsRes)
    from ctrader_open_api.messages.OpenApiModelMessages_pb2 import ProtoOATrendbarPeriod

    def start(send, finish):
        send(ProtoOASubscribeSpotsReq(ctidTraderAccountId=account_id, symbolId=[symbol_id]))

    def receive(payload, send, finish):
        if isinstance(payload, ProtoOASubscribeSpotsRes):
            send(ProtoOASubscribeLiveTrendbarReq(ctidTraderAccountId=account_id, symbolId=symbol_id,
                                                 period=ProtoOATrendbarPeriod.Value("M5")))
            return
        finish(value=True)

    out = {"start": start, "reply": (ProtoOASubscribeSpotsRes, ProtoOASubscribeLiveTrendbarRes), "receive": receive}
    return out


def spec_job(account_id, symbol_id):
    from ctrader_open_api.messages.OpenApiMessages_pb2 import ProtoOASymbolByIdReq, ProtoOASymbolByIdRes
    from google.protobuf.json_format import MessageToDict

    def start(send, finish):
        send(ProtoOASymbolByIdReq(ctidTraderAccountId=account_id, symbolId=[symbol_id]))

    def receive(payload, send, finish):
        if len(payload.symbol) != 1:
            finish(error=ValueError(f"종목 정보가 {len(payload.symbol)}개 왔다. 1개여야 한다"))
            return
        finish(value=MessageToDict(payload.symbol[0]))

    out = {"start": start, "reply": ProtoOASymbolByIdRes, "receive": receive}
    return out


def conversion_job(account_id, first_asset, last_asset):
    from ctrader_open_api.messages.OpenApiMessages_pb2 import ProtoOASymbolsForConversionReq, ProtoOASymbolsForConversionRes

    def start(send, finish):
        send(ProtoOASymbolsForConversionReq(ctidTraderAccountId=account_id, firstAssetId=first_asset,
                                            lastAssetId=last_asset))

    def receive(payload, send, finish):
        legs = [{"symbol_id": s.symbolId, "name": s.symbolName, "base": s.baseAssetId, "quote": s.quoteAssetId}
                for s in payload.symbol]
        finish(value=legs)

    out = {"start": start, "reply": ProtoOASymbolsForConversionRes, "receive": receive}
    return out


def account_job(account_id):
    from ctrader_open_api.messages.OpenApiMessages_pb2 import ProtoOATraderReq, ProtoOATraderRes

    def start(send, finish):
        send(ProtoOATraderReq(ctidTraderAccountId=account_id))

    def receive(payload, send, finish):
        t = payload.trader
        finish(value={"balance": t.balance / 10 ** t.moneyDigits, "deposit_asset_id": t.depositAssetId})

    out = {"start": start, "reply": ProtoOATraderRes, "receive": receive}
    return out


class Session:
    def __init__(self, account_id, is_live):
        from common.ctrader_account_loader import request_limit
        from common.ctrader_executor import _ensure_reactor

        self.account_id = account_id
        self.is_live = is_live
        self.limit = request_limit()
        self.reactor = _ensure_reactor()
        self.job_lock = threading.Lock()
        self.fill_lock = threading.Lock()
        self.ready = threading.Event()
        self.failure = None
        self.job = None
        self.client = None
        self.token = None
        self.refreshed = False
        self.sent = {}
        self.subscribed = set()
        self.rows = {}
        self.since = {}

    def connect(self):
        from ctrader_open_api import Client, EndPoints, TcpProtocol

        if self.client is not None:
            self.client.stopService()
        host = EndPoints.PROTOBUF_LIVE_HOST if self.is_live else EndPoints.PROTOBUF_DEMO_HOST
        self.client = Client(host, EndPoints.PROTOBUF_PORT, TcpProtocol)
        self.client.setConnectedCallback(self.on_connected)
        self.client.setDisconnectedCallback(self.on_disconnected)
        self.client.setMessageReceivedCallback(self.on_message)
        self.client.startService()

    def start(self):
        running = getattr(self.reactor, "running", False)
        self.reactor.callFromThread(self.connect) if running else self.reactor.callWhenRunning(self.connect)

    def count(self):
        day = dt.datetime.now(dt.timezone.utc).date()
        if day not in self.sent:
            self.sent = {day: 0}
        if self.sent[day] >= self.limit:
            raise RequestBudget(f"계좌 {self.account_id}: 오늘 요청 {self.sent[day]}번. 한도 {self.limit}번에 닿았다")
        self.sent[day] += 1
        if self.sent[day] % REPORT_EVERY == 0:
            print(f"[cTrader] 계좌 {self.account_id}: 오늘 요청 {self.sent[day]} / {self.limit}")

    def send(self, req):
        self.count()
        d = self.client.send(req)
        d.addErrback(lambda f: self.finish(error=RuntimeError(f"요청 실패: {f}")))

    def guard(self, fn):
        try:
            fn()
        except Exception as e:
            self.fail(e)

    def finish(self, value=None, error=None):
        job = self.job
        if job is not None and not job["future"].done():
            job["future"].set_exception(error) if error is not None else job["future"].set_result(value)

    def fail(self, error):
        if not self.ready.is_set():
            self.failure = (error, time.time())
        self.finish(error=error)

    def on_connected(self, client):
        from ctrader_open_api.messages.OpenApiMessages_pb2 import ProtoOAApplicationAuthReq

        self.guard(lambda: self.send(ProtoOAApplicationAuthReq(clientId=os.environ["CTRADER_CLIENT_ID"],
                                                              clientSecret=os.environ["CTRADER_CLIENT_SECRET"])))

    def on_disconnected(self, client, reason):
        self.ready.clear()
        self.subscribed = set()
        self.finish(error=RuntimeError(f"연결 종료: {reason}"))

    def authorize(self):
        from common.ctrader_token_store import get_tokens
        from ctrader_open_api.messages.OpenApiMessages_pb2 import ProtoOAAccountAuthReq

        self.token, _ = get_tokens()
        if not self.token:
            raise TokenError("DB 에 access token 이 없다")
        self.send(ProtoOAAccountAuthReq(ctidTraderAccountId=self.account_id, accessToken=self.token))

    def refresh(self):
        from common.ctrader_executor import refresh_shared_tokens

        try:
            refresh_shared_tokens(os.environ["CTRADER_CLIENT_ID"], os.environ["CTRADER_CLIENT_SECRET"], self.token)
        except Exception as e:
            self.fail(e)
            return
        self.reactor.callFromThread(self.guard, self.connect)

    def on_error(self, payload):
        token = payload.errorCode in TOKEN_ERRORS
        kind = TokenError if token else RuntimeError
        error = kind(f"{payload.errorCode}: {payload.description}")
        if token and not self.refreshed:
            self.refreshed = True
            self.ready.clear()
            self.finish(error=error)
            threading.Thread(target=self.refresh, daemon=True).start()
            return
        self.fail(error)

    def on_message(self, client, message):
        from ctrader_open_api import Protobuf
        from ctrader_open_api.messages.OpenApiMessages_pb2 import (
            ProtoOAAccountAuthRes, ProtoOAApplicationAuthRes, ProtoOAErrorRes, ProtoOASpotEvent)

        payload = Protobuf.extract(message)
        job = self.job
        if isinstance(payload, ProtoOAErrorRes):
            self.on_error(payload)
        elif isinstance(payload, ProtoOAApplicationAuthRes):
            self.guard(self.authorize)
        elif isinstance(payload, ProtoOAAccountAuthRes):
            self.refreshed = False
            self.ready.set()
        elif isinstance(payload, ProtoOASpotEvent):
            for bar in payload.trendbar:
                row = decode(bar)
                self.rows[payload.symbolId][row[0]] = row
        elif job is not None and isinstance(payload, job["job"]["reply"]):
            self.guard(lambda: job["job"]["receive"](payload, self.send, self.finish))

    def wait_ready(self, timeout):
        if self.failure is not None and time.time() - self.failure[1] >= AUTH_RETRY_SECONDS:
            self.failure = None
            self.reactor.callFromThread(self.guard, self.connect)
        deadline = time.time() + timeout
        while not self.ready.wait(READY_POLL_SECONDS):
            if self.failure is not None:
                raise self.failure[0]
            if time.time() > deadline:
                raise RuntimeError(f"계좌 {self.account_id}: {timeout:.0f}초 안에 인증이 끝나지 않았다")

    def run(self, job, timeout):
        with self.job_lock:
            self.wait_ready(timeout)
            fut = concurrent.futures.Future()
            self.job = {"job": job, "future": fut}
            self.reactor.callFromThread(self.guard, lambda: job["start"](self.send, self.finish))
            try:
                out = fut.result(timeout=timeout)
            finally:
                self.job = None
            return out

    def fill(self, sid, from_s, to_s, timeout):
        rows = self.run(bars_job(self.account_id, sid, from_s, to_s), timeout)
        self.rows[sid].update({r[0]: r for r in rows})

    def bars(self, sid, from_s, to_s, timeout):
        with self.fill_lock:
            if sid not in self.rows:
                self.rows[sid] = {}
            if sid not in self.subscribed:
                start = max(self.rows[sid]) if self.rows[sid] else from_s
                self.run(subscribe_job(self.account_id, sid), timeout)
                self.subscribed.add(sid)
                self.fill(sid, start, to_s, timeout)
            if sid not in self.since:
                self.since[sid] = from_s
            if from_s < self.since[sid]:
                self.fill(sid, from_s, self.since[sid], timeout)
                self.since[sid] = from_s
        starts = sorted(list(self.rows[sid]))
        out = [self.rows[sid][t] for t in starts if from_s <= t and t + BAR <= to_s]
        return out


def session(account_id, is_live):
    key = (account_id, is_live)
    with SESSIONS_LOCK:
        if key not in SESSIONS:
            SESSIONS[key] = Session(account_id, is_live)
            SESSIONS[key].start()
        out = SESSIONS[key]
    return out


def call(account_id, is_live, timeout, make_job):
    s = session(account_id, is_live)
    try:
        out = s.run(make_job(), timeout)
    except TokenError:
        out = s.run(make_job(), timeout)
    return out


@functools.lru_cache(maxsize=None)
def symbol_names(account_id, is_live):
    out = call(account_id, is_live, SYMBOL_TIMEOUT, lambda: names_job(account_id))
    return out


def name_of(account_id, is_live, candidates):
    names = symbol_names(account_id, is_live)
    hits = [name for name in candidates if name in names]
    if len(hits) != 1:
        near = [n for c in candidates for n in difflib.get_close_matches(c, names, 8, 0.4)]
        raise ValueError(f"후보 {list(candidates)} 중 계좌 {account_id} 에 있는 이름이 {len(hits)}개다. 1개여야 한다: {hits}. "
                         f"계좌의 비슷한 이름: {near}")
    return hits[0]


@functools.lru_cache(maxsize=None)
def symbol(account_id, is_live, symbol_name):
    out = call(account_id, is_live, SYMBOL_TIMEOUT, lambda: symbol_job(account_id, symbol_name))
    return out


def symbol_id(account_id, is_live, symbol_name):
    out = symbol(account_id, is_live, symbol_name)["symbol_id"]
    return out


@functools.lru_cache(maxsize=None)
def spec(account_id, is_live, symbol_name):
    sid = symbol_id(account_id, is_live, symbol_name)
    out = call(account_id, is_live, SYMBOL_TIMEOUT, lambda: spec_job(account_id, sid))
    return out


@functools.lru_cache(maxsize=None)
def conversion(account_id, is_live, first_asset, last_asset):
    out = call(account_id, is_live, SYMBOL_TIMEOUT, lambda: conversion_job(account_id, first_asset, last_asset))
    return out


def bars_of(account_id, is_live, sid, from_s, to_s, timeout):
    if from_s % BAR or to_s % BAR:
        raise ValueError(f"구간 {from_s} ~ {to_s} 가 5분 경계가 아니다")
    s = session(account_id, is_live)
    try:
        out = s.bars(sid, from_s, to_s, timeout)
    except TokenError:
        out = s.bars(sid, from_s, to_s, timeout)
    return out


def bars(account_id, is_live, symbol_name, from_s, to_s, timeout=60.0):
    out = bars_of(account_id, is_live, symbol_id(account_id, is_live, symbol_name), from_s, to_s, timeout)
    return out


def account(account_id, is_live, timeout):
    out = call(account_id, is_live, timeout, lambda: account_job(account_id))
    return out
