from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "src"))

TIMEOUT_S = 60


def load_env(path):
    env = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            env[k.strip()] = v.strip()
    return env


def run():
    from ctrader_open_api import Client, EndPoints, Protobuf, TcpProtocol
    from ctrader_open_api.messages.OpenApiMessages_pb2 import (
        ProtoOAAccountAuthReq, ProtoOAAccountAuthRes, ProtoOAApplicationAuthReq, ProtoOAApplicationAuthRes,
        ProtoOAErrorRes, ProtoOAGetAccountListByAccessTokenReq, ProtoOAGetAccountListByAccessTokenRes,
        ProtoOATraderReq, ProtoOATraderRes)
    from twisted.internet import reactor

    env = load_env(ROOT / ".env")
    client_id, secret, token = env["CTRADER_CLIENT_ID"], env["CTRADER_CLIENT_SECRET"], env["CTRADER_ACCESS_TOKEN"]
    hosts = {True: EndPoints.PROTOBUF_LIVE_HOST, False: EndPoints.PROTOBUF_DEMO_HOST}
    todo = []
    rows = []
    failed = []

    def stop(error=None):
        if error is not None:
            print(f"에러: {error}")
        if reactor.running:
            reactor.stop()

    def report():
        print(f"{'ctidTraderAccountId':20s} {'traderLogin':12s} {'종류':5s} {'brokerName':24s} {'잔고':>14s}")
        for r in rows:
            print(f"{r[0]:<20d} {r[1]:<12d} {r[2]:5s} {r[3]:24s} {r[4]:>14,.2f}")
        for line in failed:
            print(f"실패  {line}")
        stop()

    def next_account():
        if not todo:
            report()
            return
        account = todo.pop(0)
        client = Client(hosts[account.isLive], EndPoints.PROTOBUF_PORT, TcpProtocol)

        def on_message(c, message):
            payload = Protobuf.extract(message)
            if isinstance(payload, ProtoOAErrorRes):
                failed.append(f"{account.ctidTraderAccountId} (login {account.traderLogin}): {payload.errorCode} {payload.description}")
                c.stopService()
                next_account()
            elif isinstance(payload, ProtoOAApplicationAuthRes):
                c.send(ProtoOAAccountAuthReq(ctidTraderAccountId=account.ctidTraderAccountId, accessToken=token))
            elif isinstance(payload, ProtoOAAccountAuthRes):
                c.send(ProtoOATraderReq(ctidTraderAccountId=account.ctidTraderAccountId))
            elif isinstance(payload, ProtoOATraderRes):
                t = payload.trader
                kind = "live" if account.isLive else "demo"
                rows.append((account.ctidTraderAccountId, t.traderLogin, kind, t.brokerName, t.balance / 10 ** t.moneyDigits))
                c.stopService()
                next_account()

        client.setConnectedCallback(lambda c: c.send(ProtoOAApplicationAuthReq(clientId=client_id, clientSecret=secret)))
        client.setMessageReceivedCallback(on_message)
        client.startService()

    lister = Client(EndPoints.PROTOBUF_LIVE_HOST, EndPoints.PROTOBUF_PORT, TcpProtocol)

    def on_list(c, message):
        payload = Protobuf.extract(message)
        if isinstance(payload, ProtoOAErrorRes):
            stop(f"{payload.errorCode} {payload.description}")
        elif isinstance(payload, ProtoOAApplicationAuthRes):
            c.send(ProtoOAGetAccountListByAccessTokenReq(accessToken=token))
        elif isinstance(payload, ProtoOAGetAccountListByAccessTokenRes):
            todo.extend(payload.ctidTraderAccount)
            c.stopService()
            next_account()

    lister.setConnectedCallback(lambda c: c.send(ProtoOAApplicationAuthReq(clientId=client_id, clientSecret=secret)))
    lister.setMessageReceivedCallback(on_list)
    lister.startService()
    reactor.callLater(TIMEOUT_S, stop, f"{TIMEOUT_S}초 안에 끝나지 않았다")
    reactor.run()


if __name__ == "__main__":
    run()
