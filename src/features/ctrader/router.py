"""cTrader OAuth helper endpoints (local/Railway bootstrap)."""
from __future__ import annotations

import os
import secrets
from typing import Dict
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse, RedirectResponse
from common.ctrader_token_store import save_tokens

router = APIRouter(prefix="/auth/ctrader", tags=["ctrader-auth"])


@router.get("/positions")
async def ctrader_positions():
    from common.ctrader_executor import get_all_executors
    executors = get_all_executors()

    all_positions: list = []
    for account_id, ex in executors.items():
        cached = ex.get_cached_position()
        if cached and "positions" in cached:
            all_positions.extend(cached["positions"])

    return JSONResponse({
        "positions": all_positions,
        "account_count": len(executors),
        "note": "cTrader는 주문 시에만 연결됩니다. 포지션은 최근 주문 이후 캐시만 표시됩니다.",
    })


@router.post("/positions/{position_id}/close")
async def ctrader_close_position(
    position_id: int,
    volume: int = Query(...),
):
    from common.ctrader_executor import get_all_executors

    executors = get_all_executors()
    if not executors:
        raise HTTPException(status_code=503, detail="executor 없음 — 이 서버에서 cTrader 주문이 아직 없었다")

    for account_id, ex in executors.items():
        result = await ex.close_position_by_id(position_id, volume=volume)
        if result is not None:
            fill = float((result or {}).get("avgPrice") or 0)
            return JSONResponse({
                "ok": True,
                "positionId": position_id,
                "account_id": account_id,
                "fill": fill if fill > 0 else None,
                "raw": result,
            })

    raise HTTPException(status_code=404, detail=f"positionId={position_id} 청산 실패 — executor가 응답하지 않거나 포지션을 찾을 수 없습니다.")


def _build_yaml_suggestion(accounts: list) -> str:
    from common.ctrader_account_loader import account_ids

    known = account_ids()
    lines = []
    for a in accounts:
        key = str(a["ctidTraderAccountId"])
        env = "live" if a["isLive"] else "demo"
        if key in known:
            lines.append(f"# {key} (login {a['traderLogin']}): ctrader_accounts.yaml 에 있음")
        else:
            lines.append(f'# 없음 (login {a["traderLogin"]}) — 종목에 묶으려면: account: {key} ({env})')
    out = "\n".join(lines)
    return out


# ── 전략별 수동 주문 (대시보드 버튼) ─────────────────────────────────────────


async def _executor_for(strategy: str):
    import asyncio
    from common import ctrader_sizing
    from common.ctrader_executor import get_executor_unavailable_reason
    from features.strategy.common.config_loader import get_ctrader_config

    cfg = get_ctrader_config(strategy)
    if not cfg:
        return None, {}, f"'{strategy}' 에 cTrader 설정이 없습니다."
    symbol_id = await asyncio.to_thread(ctrader_sizing.symbol_id, cfg)
    reason = get_executor_unavailable_reason(account_id=cfg["ctrader_account_id"], symbol_id=symbol_id)
    if reason:
        return None, cfg, reason
    ex = await asyncio.to_thread(ctrader_sizing.executor_for, cfg)
    return ex, cfg, None


async def _quote(cfg: dict) -> dict:
    import asyncio
    import time
    from common import ctrader_sizing

    price = await asyncio.to_thread(ctrader_sizing.last_price, cfg, time.time())
    out = await asyncio.to_thread(ctrader_sizing.quote, cfg, price)
    return out


@router.get("/order/status")
async def ctrader_order_status(strategy: str = Query(...)):
    from features.strategy.common.config_loader import get_ctrader_config

    cfg = get_ctrader_config(strategy)
    if not cfg:
        return JSONResponse({"ready": False, "connected": False, "reason": "not connected", "strategy": strategy})
    try:
        quote = await _quote(cfg)
        ex, _cfg, reason = await _executor_for(strategy)
    except Exception as e:
        return JSONResponse({"ready": False, "reason": f"{type(e).__name__}: {e}", "strategy": strategy})
    last_fill = ex.get_last_fill() if ex else None
    return JSONResponse({**quote, "ready": ex is not None, "reason": reason, "strategy": strategy, "last_fill": last_fill})


@router.post("/order")
async def ctrader_order(
    strategy: str = Query(...),
    side: str = Query(..., pattern="^(long|short)$"),
    volume: int = Query(default=0, ge=0),
):
    import asyncio
    import time
    from common import ctrader_sizing

    ex, cfg, reason = await _executor_for(strategy)
    if ex is None:
        return JSONResponse({"ok": False, "error": reason}, status_code=503)
    price = await asyncio.to_thread(ctrader_sizing.last_price, cfg, time.time())
    result = await ex.open_position(cfg["ctrader_symbol"], side, price, volume=volume or None)
    if result is None:
        return JSONResponse({"ok": False, "error": "주문 실패 — 서버 로그 확인"}, status_code=502)
    return JSONResponse({"ok": True, "side": side, "price": price, "result": result})


@router.post("/order/close")
async def ctrader_order_close(
    strategy: str = Query(...),
    side: str = Query(..., pattern="^(long|short)$"),
):
    import asyncio
    from common import ctrader_sizing

    ex, cfg, reason = await _executor_for(strategy)
    if ex is None:
        return JSONResponse({"ok": False, "error": reason}, status_code=503)
    result = await ex.close_position(cfg["ctrader_symbol"], side)
    if result is None:
        return JSONResponse({"ok": False, "error": "청산 실패 — 서버 로그 확인"}, status_code=502)
    from common.ctrader_deals import verify_position
    try:
        check = await verify_position(
            account_id=cfg["ctrader_account_id"],
            env=cfg["ctrader_env"],
            symbol_id=await asyncio.to_thread(ctrader_sizing.symbol_id, cfg),
            units_per_lot=await asyncio.to_thread(ctrader_sizing.lot_size, cfg),
            position_id=result["positionId"],
        )
    except RuntimeError as e:
        return JSONResponse({"ok": False, "closed": True, "error": f"청산됨 — 판정 실패: {e}"}, status_code=502)
    return JSONResponse({"ok": True, "side": side, "result": result, "check": check})


# ── OAuth 흐름 ───────────────────────────────────────────────────────────────

_TOKEN_BASE = "https://openapi.ctrader.com/apps/token"
_AUTH_BASE = "https://id.ctrader.com/my/settings/openapi/grantingaccess/"
_state_store: Dict[str, bool] = {}


def _required_env() -> tuple[str, str, str]:
    out = (os.environ["CTRADER_CLIENT_ID"], os.environ["CTRADER_CLIENT_SECRET"], os.environ["CTRADER_REDIRECT_URI"])
    return out


@router.get("/login")
async def ctrader_login(scope: str = Query("trading", pattern="^(trading|accounts)$")):
    """Redirect to cTrader consent page."""
    client_id, _, redirect_uri = _required_env()
    state = secrets.token_urlsafe(24)
    _state_store[state] = True
    query = urlencode({
        "client_id":    client_id,
        "redirect_uri": redirect_uri,
        "scope":        scope,
        "product":      "web",
        "state":        state,
    })
    return RedirectResponse(url=f"{_AUTH_BASE}?{query}", status_code=302)


@router.get("/callback")
async def ctrader_callback(
    code:  str = Query(...),
    state: str = Query(default=""),
):
    """Exchange code → token. 결과를 env에 바로 저장."""
    client_id, client_secret, redirect_uri = _required_env()
    if not state or not _state_store.pop(state, None):
        raise HTTPException(status_code=400, detail="Invalid or missing OAuth state")

    params = {
        "grant_type":    "authorization_code",
        "code":          code,
        "redirect_uri":  redirect_uri,
        "client_id":     client_id,
        "client_secret": client_secret,
    }
    async with httpx.AsyncClient(timeout=15) as client:
        res = await client.get(_TOKEN_BASE, params=params)
    if res.status_code >= 400:
        raise HTTPException(status_code=502, detail=f"Token exchange failed: {res.text[:400]}")

    token = res.json() if res.content else {}
    access_token  = token.get("accessToken") or token.get("access_token", "")
    refresh_token = token.get("refreshToken") or token.get("refresh_token", "")

    if not access_token or not refresh_token:
        raise HTTPException(status_code=502, detail=f"Token response has no token: {sorted(token)}")
    save_tokens(access_token, refresh_token)

    response = {"ok": True, "message": "Token saved to DB."}

    # 이 토큰이 인증 가능한 전체 계좌 목록 + ctrader_accounts.yaml 추천 문구.
    # 파일은 자동으로 안 바꾸고 텍스트만 응답에 실어준다 — 실거래 계좌라 사람이 확인 후 복붙.
    if access_token:
        try:
            import asyncio
            from common.ctrader_executor import fetch_account_list_by_token
            accounts = await asyncio.get_event_loop().run_in_executor(
                None, fetch_account_list_by_token, client_id, client_secret, access_token, 15.0,
            )
            response["fetched_accounts"]  = accounts
            response["yaml_suggestion"]   = _build_yaml_suggestion(accounts)
        except Exception as e:
            response["account_fetch_error"] = str(e)

    return JSONResponse(response)


# ── 토큰 갱신 ────────────────────────────────────────────────────────────────

@router.get("/refresh")
async def ctrader_refresh():
    import asyncio
    from common.ctrader_executor import refresh_shared_tokens

    from common.ctrader_token_store import get_tokens

    client_id, client_secret, _ = _required_env()
    stale, _ = get_tokens()
    try:
        await asyncio.get_event_loop().run_in_executor(None, refresh_shared_tokens, client_id, client_secret, stale)
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"ok": True, "message": "Token refreshed in DB."}
