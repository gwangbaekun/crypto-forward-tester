import asyncio
import sys
import types
import unittest
from unittest import mock

from features.strategy.common import strategy_loop

NAME = "loop_probe"
SYMBOL = "NAS100"
RUNNER = "loop_probe_runner"
ENGINE = f"features.strategy.{NAME}.engine"
CFG = {"module": RUNNER, "fn": "get_state", "timeframes": ["5m"], "entry_tf": "5m", "intrabar_exit": False}


class Starved(BaseException):
    pass


class Engine:
    def get_position(self):
        out = {"side": "long"}
        return out


class Probe:
    def __init__(self):
        self.calls = 0
        self.other_ran = False

    async def get_state(self, symbol, tfs):
        self.calls += 1
        if self.calls > 1 and not self.other_ran:
            raise Starved(f"다른 task 가 돌기 전에 get_state 를 {self.calls}번째 불렀다")
        return {}

    async def other(self):
        self.other_ran = True

    def modules(self):
        runner = types.ModuleType(RUNNER)
        runner.get_state = self.get_state
        engine = types.ModuleType(ENGINE)
        engine.get_engine = Engine
        out = {RUNNER: runner, ENGINE: engine}
        return out


async def no_wait(entry_tf, pre_entry_seconds=0.0):
    await asyncio.sleep(0)


async def run(probe):
    loop_task = asyncio.create_task(strategy_loop._strategy_loop(NAME, CFG, SYMBOL))
    await asyncio.create_task(probe.other())
    error = loop_task.exception() if loop_task.done() else None
    loop_task.cancel()
    return error


class StrategyLoopTests(unittest.TestCase):
    def test_holding_position_without_intrabar_exit_lets_other_tasks_run(self):
        probe = Probe()
        with mock.patch.dict(sys.modules, probe.modules()), \
                mock.patch.object(strategy_loop, "_sleep_until_next_trigger", no_wait):
            error = asyncio.run(run(probe))
        self.assertIsNone(error)


if __name__ == "__main__":
    unittest.main()
