from __future__ import annotations

import concurrent.futures
import difflib
import functools
import os

BAR = 300
CHUNK = 86400
PRICE_SCALE = 1e5
SYMBOL_TIMEOUT = 60.0
TOKEN_ERRORS = {"CH_ACCESS_TOKEN_INVALID", "OA_AUTH_TOKEN_EXPIRED", "ACCESS_DENIED"}


class TokenError(RuntimeError):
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


def fetch(account_id, is_live, access_token, timeout, job):
    from common.ctrader_executor import _ensure_reactor
    from ctrader_open_api import Client, EndPoints, Protobuf, TcpProtocol
    from ctrader_open_api.messages.OpenApiMessages_pb2 import (
        ProtoOAAccountAuthReq, ProtoOAAccountAuthRes, ProtoOAApplicationAuthReq, ProtoOAApplicationAuthRes,
        ProtoOAErrorRes)

    reactor = _ensure_reactor()
    fut = concurrent.futures.Future()

    def build():
        host = EndPoints.PROTOBUF_LIVE_HOST if is_live else EndPoints.PROTOBUF_DEMO_HOST
        client = Client(host, EndPoints.PROTOBUF_PORT, TcpProtocol)

        def finish(value=None, error=None):
            if not fut.done():
                fut.set_exception(error) if error is not None else fut.set_result(value)
            client.stopService()

        def send(req):
            d = client.send(req)
            d.addErrback(lambda f: finish(error=RuntimeError(f"요청 실패: {f}")))

        def on_connected(c):
            send(ProtoOAApplicationAuthReq(clientId=os.environ["CTRADER_CLIENT_ID"],
                                           clientSecret=os.environ["CTRADER_CLIENT_SECRET"]))

        def on_message(c, message):
            payload = Protobuf.extract(message)
            if isinstance(payload, ProtoOAErrorRes):
                kind = TokenError if payload.errorCode in TOKEN_ERRORS else RuntimeError
                finish(error=kind(f"{payload.errorCode}: {payload.description}"))
            elif isinstance(payload, ProtoOAApplicationAuthRes):
                send(ProtoOAAccountAuthReq(ctidTraderAccountId=account_id, accessToken=access_token))
            elif isinstance(payload, ProtoOAAccountAuthRes):
                job["start"](send, finish)
            elif isinstance(payload, job["reply"]):
                job["receive"](payload, send, finish)

        def on_disconnected(c, reason):
            finish(error=RuntimeError(f"연결 종료: {reason}"))

        client.setConnectedCallback(on_connected)
        client.setDisconnectedCallback(on_disconnected)
        client.setMessageReceivedCallback(on_message)
        client.startService()

    reactor.callFromThread(build) if getattr(reactor, "running", False) else reactor.callWhenRunning(build)
    out = fut.result(timeout=timeout)
    return out


def call(account_id, is_live, timeout, make_job):
    from common.ctrader_executor import refresh_shared_tokens
    from common.ctrader_token_store import get_tokens

    access_token, _ = get_tokens()
    if not access_token:
        raise TokenError("DB 에 access token 이 없다")
    try:
        out = fetch(account_id, is_live, access_token, timeout, make_job())
    except TokenError:
        access_token = refresh_shared_tokens(os.environ["CTRADER_CLIENT_ID"], os.environ["CTRADER_CLIENT_SECRET"], access_token)
        out = fetch(account_id, is_live, access_token, timeout, make_job())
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
    out = call(account_id, is_live, timeout, lambda: bars_job(account_id, sid, from_s, to_s))
    return out


def bars(account_id, is_live, symbol_name, from_s, to_s, timeout=60.0):
    out = bars_of(account_id, is_live, symbol_id(account_id, is_live, symbol_name), from_s, to_s, timeout)
    return out


def account(account_id, is_live, timeout):
    out = call(account_id, is_live, timeout, lambda: account_job(account_id))
    return out
