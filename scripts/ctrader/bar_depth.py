from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from features.strategy.nas100_cellophane_data import ctrader_feed as F

DAY = 86400
WEEK = 7 * DAY
START = int(dt.datetime(2012, 1, 2, tzinfo=dt.UTC).timestamp())


def names_with(account_id, is_live, access_token, timeout):
    from common.ctrader_executor import _ensure_reactor
    from ctrader_open_api import Client, EndPoints, Protobuf, TcpProtocol
    from ctrader_open_api.messages.OpenApiMessages_pb2 import (
        ProtoOAAccountAuthReq, ProtoOAAccountAuthRes, ProtoOAApplicationAuthReq, ProtoOAApplicationAuthRes,
        ProtoOAErrorRes, ProtoOASymbolsListReq, ProtoOASymbolsListRes)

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
            client.send(req).addErrback(lambda f: finish(error=RuntimeError(f"요청 실패: {f}")))

        def on_message(c, message):
            payload = Protobuf.extract(message)
            if isinstance(payload, ProtoOAErrorRes):
                kind = F.TokenError if payload.errorCode in F.TOKEN_ERRORS else RuntimeError
                finish(error=kind(f"{payload.errorCode}: {payload.description}"))
            elif isinstance(payload, ProtoOAApplicationAuthRes):
                send(ProtoOAAccountAuthReq(ctidTraderAccountId=account_id, accessToken=access_token))
            elif isinstance(payload, ProtoOAAccountAuthRes):
                send(ProtoOASymbolsListReq(ctidTraderAccountId=account_id))
            elif isinstance(payload, ProtoOASymbolsListRes):
                finish(value=sorted(s.symbolName for s in payload.symbol))

        client.setConnectedCallback(lambda c: send(ProtoOAApplicationAuthReq(
            clientId=os.environ["CTRADER_CLIENT_ID"], clientSecret=os.environ["CTRADER_CLIENT_SECRET"])))
        client.setDisconnectedCallback(lambda c, reason: finish(error=RuntimeError(f"연결 종료: {reason}")))
        client.setMessageReceivedCallback(on_message)
        client.startService()

    reactor.callFromThread(build) if getattr(reactor, "running", False) else reactor.callWhenRunning(build)
    out = fut.result(timeout=timeout)
    return out


def symbol_names(account_id, is_live):
    from common.ctrader_executor import refresh_shared_tokens
    from common.ctrader_token_store import get_tokens

    access_token, _ = get_tokens()
    if not access_token:
        raise F.TokenError("DB 에 access token 이 없다")
    try:
        out = names_with(account_id, is_live, access_token, 60.0)
    except F.TokenError:
        access_token = refresh_shared_tokens(os.environ["CTRADER_CLIENT_ID"], os.environ["CTRADER_CLIENT_SECRET"], access_token)
        out = names_with(account_id, is_live, access_token, 60.0)
    return out


def week_bars(account_id, is_live, name, start):
    rows = F.bars(account_id, is_live, name, start, start + WEEK)
    return rows


def oldest(account_id, is_live, name, now):
    lo, hi = 0, (now - WEEK - START) // WEEK
    if not week_bars(account_id, is_live, name, START + hi * WEEK):
        raise RuntimeError(f"{name}: 최근 1주에 5분 봉이 없다")
    head = week_bars(account_id, is_live, name, START)
    if head:
        return head[0][0]
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if week_bars(account_id, is_live, name, START + mid * WEEK):
            hi = mid
        else:
            lo = mid
    first = week_bars(account_id, is_live, name, START + hi * WEEK)[0][0]
    return first


def stamp(s):
    out = dt.datetime.fromtimestamp(s, dt.UTC).strftime("%Y-%m-%d %H:%M")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ctid", type=int, required=True)
    ap.add_argument("--is-live", choices=["true", "false"], required=True)
    ap.add_argument("names", nargs="*")
    a = ap.parse_args()
    is_live = a.is_live == "true"
    names = symbol_names(a.ctid, is_live)
    print(f"계좌 {a.ctid} 상품 {len(names)}개")
    print(" | ".join(names))
    unknown = [n for n in a.names if n not in names]
    if unknown:
        raise SystemExit(f"계좌에 없는 이름: {unknown}")
    now = int(time.time()) // F.BAR * F.BAR
    for name in a.names:
        recent = week_bars(a.ctid, is_live, name, now - WEEK)
        first = oldest(a.ctid, is_live, name, now)
        print(f"{name}  가장 오래된 5분 봉 {stamp(first)}  마지막 {stamp(recent[-1][0])}  최근 1주 봉 {len(recent):,}개")


if __name__ == "__main__":
    main()
