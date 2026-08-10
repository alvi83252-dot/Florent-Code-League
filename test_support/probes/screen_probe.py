"""One-shot path diagnostic; not submission code."""

from collections import deque

from fcode import Controller, Direction, EntityType, Environment, Position


CARDINALS = (Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST)


class Player:
    def run(self, ct: Controller) -> None:
        if ct.get_entity_type() == EntityType.CORE:
            origin = ct.get_position()
            ct.write_store(0, origin.x + 1)
            ct.write_store(1, origin.y + 1)
            for direction in CARDINALS:
                site = origin.add(direction)
                if ct.can_spawn(site):
                    ct.spawn_builder(site)
                    return
        if ct.get_entity_type() != EntityType.BUILDER_BOT:
            return
        position = ct.get_position()
        core = Position(ct.read_store(0) - 1, ct.read_store(1) - 1)
        target = Position(ct.get_map_width() - 2 - core.x, ct.get_map_height() - 2 - core.y)
        destinations = {target.add(direction) for direction in CARDINALS}
        queue = deque([core])
        previous = {core: None}
        finish = None
        while queue:
            current = queue.popleft()
            if current in destinations:
                finish = current
                break
            for direction in CARDINALS:
                following = current.add(direction)
                if following in previous or ct.get_tile_env(following) != Environment.EMPTY:
                    continue
                previous[following] = current
                queue.append(following)
        path = []
        while finish is not None:
            path.append(finish)
            finish = previous[finish]
        path.reverse()
        waypoint = path[len(path) // 2] if path else position
        ct.resign(
            f"round={ct.get_current_round()};pos={position};core={core};target={target};"
            f"path={len(path)};waypoint={waypoint}"
        )
