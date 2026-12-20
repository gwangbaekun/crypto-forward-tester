from pathlib import Path

from features.strategy.cellophane.build import build

STRATEGY = build(Path(__file__).resolve().parent / "config.yaml")
get_state = STRATEGY.get_state
