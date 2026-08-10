"""Probe: which telemetry channels escape a running bot?

Result: stdout is swallowed; stderr and ordinary file writes both survive.
Set PROBE_LOG to choose the file. Every other probe here relies on this.
"""

import os
import sys

from fcode import Controller, EntityType

LOG = os.environ.get("PROBE_LOG", "/tmp/probe_telemetry.txt")


class Player:
    def __init__(self):
        self.done = False

    def run(self, ct: Controller) -> None:
        if self.done or ct.get_entity_type() != EntityType.CORE:
            return
        self.done = True
        round_number = ct.get_current_round()
        print("TELEMETRY_STDOUT round=%d" % round_number, flush=True)
        print("TELEMETRY_STDERR round=%d" % round_number, file=sys.stderr, flush=True)
        with open(LOG, "w") as handle:
            handle.write("TELEMETRY_FILE round=%d\n" % round_number)
