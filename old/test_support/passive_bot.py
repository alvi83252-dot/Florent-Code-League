"""Inert local opponent for deterministic opening diagnostics only."""

from fcode import Controller


class Player:
    def run(self, ct: Controller) -> None:
        return
