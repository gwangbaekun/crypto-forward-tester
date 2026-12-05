import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

_MUTE_PATHS = {"/health", "/execute/status"}

class _AccessLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return not any(p in msg for p in _MUTE_PATHS)

logging.getLogger("uvicorn.access").addFilter(_AccessLogFilter())

from common.binance_price_ws import BinancePriceWS
from db.session import init_db
from features.auth.config import get_auth_config
from features.auth.middleware import AccessGateMiddleware
from features.auth.router import router as access_auth_router
from features.ctrader.router import router as ctrader_auth_router
from features.data_explorer.router import router as data_explorer_router
from features.site_index.router import router as site_index_router
from features.strategy.router_registry import include_strategy_routers
from features.strategy.router import router as strategy_router
from features.strategy.polymarket.router import router as polymarket_router
from features.strategy.common.master_dashboard_router import router as master_dashboard_router


async def startup_binance_price_ws() -> None:
    try:
        symbols = ["btcusdt", "ethusdt"]
        try:
            from features.strategy.common.config_loader import get_master_config
            for cfg in (get_master_config() or {}).values():
                if not isinstance(cfg, dict) or not cfg.get("enabled"):
                    continue
                sym = str(cfg.get("symbol") or "").strip().lower()
                if sym.endswith("usdt"):
                    symbols.append(sym)
        except Exception:
            pass
        BinancePriceWS().start(list(dict.fromkeys(symbols)))
    except Exception as exc:
        print(f"[BinancePriceWS] startup skipped: {exc}")


async def startup_ctrader() -> None:
    print("[cTrader] lazy connect 모드 — 주문(체결) 시에만 연결. startup 사전 연결 없음.")
    asyncio.create_task(_ctrader_token_healthcheck())


async def _ctrader_token_healthcheck() -> None:
    import os
    try:
        from common.ctrader_token_store import get_tokens
        from common.ctrader_executor import _tg, fetch_account_list_by_token, refresh_shared_tokens
        from common.ctrader_account_loader import get_enabled_accounts

        client_id     = os.environ.get("CTRADER_CLIENT_ID", "").strip()
        client_secret = os.environ.get("CTRADER_CLIENT_SECRET", "").strip()
        access_token, _ = get_tokens()
        source = "DB"

        if not (client_id and client_secret and access_token):
            msg = "[cTrader][healthcheck] ❌ client id · secret 또는 DB 의 access token 이 없다 → /auth/ctrader/login 으로 로그인해야 한다"
            print(msg)
            _tg(msg)
            return

        loop = asyncio.get_event_loop()
        try:
            accounts = await loop.run_in_executor(
                None, fetch_account_list_by_token, client_id, client_secret, access_token, 15.0,
            )
        except Exception as e:
            print(f"[cTrader][healthcheck] ❌ access token 무효 (source={source}): {e} → refresh 시도")
            try:
                access_token = await loop.run_in_executor(None, refresh_shared_tokens, client_id, client_secret, access_token)
                accounts = await loop.run_in_executor(
                    None, fetch_account_list_by_token, client_id, client_secret, access_token, 15.0,
                )
                source = "refresh"
            except Exception as e2:
                msg = f"[cTrader][healthcheck] ❌ token refresh 실패: {e2} → /auth/ctrader/login 으로 다시 로그인해야 한다"
                print(msg)
                _tg(msg)
                return

        granted = {a["ctidTraderAccountId"] for a in accounts}
        print(f"[cTrader][healthcheck] ✅ access token 유효 (source={source}) — grant 계좌 {len(accounts)}개")
        for a in accounts:
            print(f"[cTrader][healthcheck]    ctid={a['ctidTraderAccountId']} login={a['traderLogin']} {'LIVE' if a['isLive'] else 'demo'}")

        for firm, cfg in get_enabled_accounts().items():
            acc_id = int(cfg.get("account_id") or 0)
            mark = "✅ grant됨" if acc_id in granted else "❌ 토큰이 grant 안 함 — 인증 실패 예정 (재-OAuth 필요)"
            print(f"[cTrader][healthcheck]    enabled '{firm}' account={acc_id} → {mark}")
    except Exception as e:
        print(f"[cTrader][healthcheck] 예외: {e}")
        return
    await _ctrader_symbol_warmup()


async def _ctrader_symbol_warmup() -> None:
    from common import ctrader_sizing
    from common.ctrader_executor import _tg
    from features.strategy.common.config_loader import get_ctrader_config, get_enabled_strategies
    from features.strategy.nas100_cellophane_data import ctrader_feed

    accounts = {}
    for key, strat in get_enabled_strategies().items():
        if "ctrader_account" not in strat:
            continue
        try:
            cfg = get_ctrader_config(key)
            s = await asyncio.to_thread(ctrader_sizing.spec, cfg)
        except Exception as e:
            msg = f"[cTrader][warmup] ❌ {key}: 종목 명세를 받지 못했다 ({type(e).__name__}: {e})"
            print(msg)
            _tg(msg)
            continue
        line = (f"{key}: {cfg['ctrader_symbol']} id={s['symbolId']} lotSize={s['lotSize']} step={s['stepVolume']} "
                f"min={s['minVolume']} max={s['maxVolume']}")
        accounts.setdefault((cfg["ctrader_account_id"], cfg["ctrader_env"]), []).append(line)

    for (account_id, env), lines in accounts.items():
        try:
            balance = await asyncio.to_thread(ctrader_feed.balance, account_id, env == "live", ctrader_sizing.TIMEOUT)
        except Exception as e:
            msg = f"[cTrader][warmup] ❌ 계좌 {account_id} ({env}): 잔고를 받지 못했다 ({type(e).__name__}: {e})"
            print(msg)
            _tg(msg)
            continue
        msg = "\n".join([f"[cTrader][warmup] ✅ 계좌 {account_id} ({env}) 연결됨 · 잔고 {balance:,.2f}"] + lines)
        print(msg)
        _tg(msg)


_VALUE_SCAN_POLL_SEC = 600


async def _run_market_scan_if_due(market: str) -> bool:
    from features.strategy.value_scan.engine import get_scan_status, run_daily
    from features.strategy.value_scan.scan_schedule import should_run_catchup

    if not should_run_catchup(market):
        return False
    status = await get_scan_status()
    if status.get("running"):
        return False
    print(f"[ValueScan] catch-up scan starting: {market.upper()}")
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, lambda: run_daily(markets=[market]))
    print(f"[ValueScan] catch-up scan done: {market.upper()}")
    return True


_DRAWDOWN_POLL_SEC = 1800


async def _drawdown_scheduler() -> None:
    from features.strategy.drawdown_signal.cache import dd_cache
    from features.strategy.drawdown_signal.engine import is_due, run_exclusive

    await asyncio.sleep(20)
    while True:
        try:
            if is_due():
                r = await asyncio.to_thread(run_exclusive)
                if r is not None:
                    dd_cache.invalidate()
                    print(f"[Drawdown] 열림 {r['open']} · 신규 {len(r['new_signals'])} · "
                          f"청산 {len(r['closed'])} · OOS {r['out_of_sample']}")
        except Exception as exc:
            print(f"[Drawdown] scheduler tick error: {exc}")
        await asyncio.sleep(_DRAWDOWN_POLL_SEC)


async def _value_scan_scheduler() -> None:
    from features.strategy.value_scan.scan_schedule import build_schedule_status

    await asyncio.sleep(15)
    for market in ("kospi", "nasdaq"):
        try:
            await _run_market_scan_if_due(market)
        except Exception as exc:
            print(f"[ValueScan] startup catch-up {market} failed: {exc}")

    while True:
        try:
            st = build_schedule_status(running=False)
            pending = [m for m, due in st.get("catchup_pending", {}).items() if due]
            if pending:
                print(f"[ValueScan] catch-up pending: {', '.join(pending)}")
            for market in ("kospi", "nasdaq"):
                try:
                    await _run_market_scan_if_due(market)
                except Exception as exc:
                    print(f"[ValueScan] catch-up {market} error: {exc}")
        except Exception as exc:
            print(f"[ValueScan] scheduler tick error: {exc}")
        await asyncio.sleep(_VALUE_SCAN_POLL_SEC)


async def _us_options_chain_scheduler() -> None:
    from features.collectors import us_options_chain

    await asyncio.sleep(20)
    while True:
        try:
            result = await asyncio.to_thread(us_options_chain.collect)
            print(f"[Collector] us_options_chain {result}")
        except Exception as exc:
            print(f"[Collector] us_options_chain 실패: {exc}")
        await asyncio.sleep(1800)


async def _us_etf_daily_scheduler() -> None:
    from features.collectors import us_etf_daily

    await asyncio.sleep(60)
    while True:
        try:
            result = await asyncio.to_thread(us_etf_daily.collect)
            print(f"[Collector] us_etf_daily {result}")
        except Exception as exc:
            print(f"[Collector] us_etf_daily 실패: {exc}")
        await asyncio.sleep(21600)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    from features.collectors.retention import maintain_storage
    cleanup = await asyncio.to_thread(maintain_storage)
    print(f"[Retention] us_options_chain {cleanup}")
    from features.strategy.polymarket.fade.watchlist_seed import seed_watchlist_from_config
    seed_watchlist_from_config()
    await startup_binance_price_ws()
    await startup_ctrader()
    try:
        from features.strategy.common.strategy_loop import run_all_strategy_loops
        strategy_task = asyncio.create_task(run_all_strategy_loops())
    except Exception as exc:
        print(f"[StrategyLoop] startup skipped: {exc}")
        strategy_task = None

    try:
        from features.strategy.polymarket.runner import run_polymarket
        polymarket_task = asyncio.create_task(run_polymarket())
    except Exception as exc:
        print(f"[Polymarket] startup skipped: {exc}")
        polymarket_task = None

    scan_task = asyncio.create_task(_value_scan_scheduler())
    drawdown_task = asyncio.create_task(_drawdown_scheduler())
    options_task = asyncio.create_task(_us_options_chain_scheduler())
    etf_task = asyncio.create_task(_us_etf_daily_scheduler())
    yield
    scan_task.cancel()
    drawdown_task.cancel()
    options_task.cancel()
    etf_task.cancel()
    try:
        await scan_task
    except asyncio.CancelledError:
        pass
    if polymarket_task:
        polymarket_task.cancel()
        try:
            await polymarket_task
        except asyncio.CancelledError:
            pass
    if strategy_task:
        strategy_task.cancel()
        try:
            await strategy_task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="BTC Forward Test API", lifespan=lifespan)

_auth_cfg = get_auth_config()
app.add_middleware(AccessGateMiddleware)
if _auth_cfg.enabled:
    print(
        f"[Auth] 접근 게이트 ON — guest TTL {_auth_cfg.guest_ttl_hours}h, "
        f"admin 세션 {_auth_cfg.admin_ttl_days}d. 패스 발급: /admin/access"
    )
else:
    print("[Auth] ⚠️ AUTH_ENABLED=false — 전체 공개 상태입니다.")


@app.get("/health")
async def health() -> dict:
    return {"ok": True}


app.include_router(access_auth_router)
app.include_router(data_explorer_router)
app.include_router(site_index_router)
app.include_router(master_dashboard_router)
app.include_router(ctrader_auth_router)
app.include_router(strategy_router)
app.include_router(polymarket_router)
include_strategy_routers(app)

_project_root = Path(__file__).resolve().parents[2]
_static_dir = _project_root / "static"
if _static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(_static_dir)), name="static")


if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
