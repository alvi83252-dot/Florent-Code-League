"""Inert opponent: never acts. Used to isolate our own mechanics in probes."""

from fcode import Controller


class Player:
    def run(self, ct: Controller) -> None:
        return
