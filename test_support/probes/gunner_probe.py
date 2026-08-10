"""One-shot local diagnostic for the documented hypothetical-turret API.

Not submission code.  It reports through the normal local-match resignation
message, then is removed after the engine behaviour has been established.
"""

from fcode import Controller, Direction, EntityType


class Player:
    def run(self, ct: Controller) -> None:
        if ct.get_entity_type() == EntityType.CORE:
            for direction in (Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST):
                site = ct.get_position().add(direction)
                if ct.can_spawn(site):
                    ct.spawn_builder(site)
                    return
        if ct.get_entity_type() != EntityType.BUILDER_BOT:
            return
        position = ct.get_position()
        target = type(position)(ct.get_map_width() - 2 - position.x, ct.get_map_height() - 2 - position.y)
        parts: list[str] = []
        for direction in (Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST):
            site = position.add(direction)
            try:
                raw = len(ct.get_attackable_tiles_from(site, Direction.EAST, EntityType.GUNNER))
                line = ct.can_fire_from(site, Direction.EAST, EntityType.GUNNER, target)
                build = ct.can_build_gunner(site, Direction.EAST)
                parts.append(f"{direction.value[0]}:{raw}/{int(line)}/{int(build)}")
            except Exception as error:
                parts.append(f"{direction.value[0]}:ERR:{type(error).__name__}")
        ct.resign(f"id={ct.get_id()},round={ct.get_current_round()},pos={position};" + ";".join(parts))
