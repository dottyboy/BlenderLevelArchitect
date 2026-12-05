"""Gameplay data for the game package: spawns, loot, triggers, and locked rooms whose keys can always be reached."""

import random
from collections import deque


MAX_LOCK_EDGES = 4              # a room with more ways in than this is too open to lock
ENEMY_SAFE_STEPS = 4            # no enemy this close (in cells walked) to the entrance


def _room_cells(room, walkable):
    return {(x, y, room["z"]) for x in range(room["x"], room["x"] + room["w"])
            for y in range(room["y"], room["y"] + room["l"]) if (x, y, room["z"]) in walkable}


def _is_port(room, inside, outside):
    """A round room's ring is open only at the middle of a side."""
    if outside[0] != inside[0]:
        return inside[1] == room["y"] + room["l"] // 2
    return inside[0] == room["x"] + room["w"] // 2


def passage_graph(walkable, rooms, stair_links, holes=()):
    """cell -> set of cells a character can step to. holes: cells without a floor (the blueprint's floor_opening)."""
    ringed = [(r, _room_cells(r, walkable)) for r in rooms if r.get("shape") == "ROUND" and r.get("ports")]
    graph = {c: set() for c in walkable}
    stairs = {}                                                 # stair cell -> the way it climbs, in cells
    for link in stair_links:
        stairs[(link["cell"][0], link["cell"][1], link["from_z"])] = (link["dir"][0], -link["dir"][1])    # engine direction
    openings = set(holes)

    def join(a, b):
        graph[a].add(b)
        graph[b].add(a)

    for c in walkable:
        x, y, z = c
        for n in ((x + 1, y, z), (x, y + 1, z)):
            if n not in walkable or c in stairs or n in stairs or c in openings or n in openings:
                continue
            if any((c in cells) != (n in cells) and not _is_port(r, c if c in cells else n, n if c in cells else c)
                   for r, cells in ringed):
                continue
            join(c, n)
    for (x, y, z), (dx, dy) in stairs.items():                  # a stairwell is a solid block: in at the foot, out at the top
        foot, ahead, top = (x - dx, y - dy, z), (x + dx, y + dy, z), (x + dx, y + dy, z + 1)
        if foot in walkable and foot not in openings:
            join((x, y, z), foot)
        if ahead in stairs:
            join((x, y, z), ahead)
        elif top in walkable and top not in openings:
            join((x, y, z), top)
    return graph


def _distances(graph, start, closed=frozenset()):
    seen = {start: 0}
    queue = deque([start])
    while queue:
        c = queue.popleft()
        for n in graph[c]:
            if n not in seen and frozenset((c, n)) not in closed:
                seen[n] = seen[c] + 1
                queue.append(n)
    return seen


def solve_locks(graph, start, locks):
    """Plays the level: walk, pick up every key in reach, open its lock, repeat. Returns (cells reached, ids of locks opened)."""
    opened = set()
    while True:
        closed = {e for lock in locks if lock["id"] not in opened for e in lock["edges"]}
        reached = _distances(graph, start, closed)
        found = {lock["id"] for lock in locks if lock["key_cell"] in reached} - opened
        if not found:
            return set(reached), opened
        opened |= found


def _place_locks(rng, graph, start, goal, room_cells, free, count):
    """Locks whole rooms (every way in). Rooms the exit cannot be reached without come first, so the keys matter."""
    everything = set(_distances(graph, start))
    candidates = []
    for i, cells in enumerate(room_cells):
        edges = {frozenset((c, n)) for c in cells for n in graph[c] if n not in cells}
        if not cells or start in cells or not 1 <= len(edges) <= MAX_LOCK_EDGES or not cells <= everything:
            continue
        needed = goal is not None and goal not in _distances(graph, start, edges)
        candidates.append((not needed, rng.random(), i, edges, needed))
    locks = []
    for _, _, i, edges, needed in sorted(candidates, key=lambda c: c[:2]):
        if len(locks) >= count:
            break
        lock = {"id": len(locks) + 1, "room": i, "edges": edges, "key_cell": None, "required": needed}
        # The key goes somewhere reachable with this door shut (earlier keys may be used on the way), as far in as it can.
        reach, _ = solve_locks(graph, start, locks + [lock])
        taken = {l["key_cell"] for l in locks}
        spots = sorted(c for c in reach & free if c not in room_cells[i] and c not in taken)
        if not spots:
            continue
        depth = _distances(graph, start)
        spots.sort(key=lambda c: depth[c])
        lock["key_cell"] = rng.choice(spots[len(spots) // 2:])
        reach, opened = solve_locks(graph, start, locks + [lock])
        if len(opened) == len(locks) + 1 and reach == everything:        # nothing may become unobtainable
            locks.append(lock)
    return locks


def build_gameplay(walkable, rooms, stair_links, entrance, exit_cell, seed, pos, enemy_density=0.05, loot_chance=0.5, lock_count=1,
                   occupied=(), holes=()):
    """Pure data. occupied: cells holding furniture, where nothing is put. walkable: set of (x, y, z) cells; rooms: the blueprint's room records; stair_links: _stair_links(); pos(cell) gives
    the engine position. The same seed and settings give the same result. Returns the "gameplay" block of the game package, with
    positions as {"floor", "cell", "pos"}."""
    rng = random.Random(seed * 7919 + 17)
    graph = passage_graph(walkable, rooms, stair_links, holes)
    stair_cells = {(l["cell"][0], l["cell"][1], l["from_z"]) for l in stair_links}
    start = entrance if entrance in graph else min(graph, default=None)
    if start is None:
        return None
    depth = _distances(graph, start)
    free = {c for c in depth if c not in stair_cells and c not in (start, exit_cell) and c not in occupied and c not in holes}
    room_cells = [_room_cells(r, walkable) for r in rooms]
    for r, cells in zip(rooms, room_cells):                      # round rooms: the grid's corners lie outside the ring
        if r.get("shape") == "ROUND":
            outside = {c for c in cells if ((c[0] - r["x"] - (r["w"] - 1) / 2) / (r["w"] / 2)) ** 2
                       + ((c[1] - r["y"] - (r["l"] - 1) / 2) / (r["l"] / 2)) ** 2 > 0.75}
            free -= outside
    locks = _place_locks(rng, graph, start, exit_cell if exit_cell in depth else None, room_cells, free, lock_count)
    used = {l["key_cell"] for l in locks}

    def mark(cell, **extra):
        return dict({"floor": cell[2], "cell": [cell[0], cell[1]], "pos": pos(cell)}, **extra)

    def take(cells):
        spots = sorted(c for c in cells if c in free and c not in used)
        if not spots:
            return None
        cell = rng.choice(spots)
        used.add(cell)
        return cell

    loot, enemies, triggers = [], [], []
    locked_rooms = {l["room"] for l in locks}
    for i, cells in enumerate(room_cells):
        if not cells:
            continue
        triggers.append({"type": "enter_room", "room": i, "floor": rooms[i]["z"], "cells": sorted([c[0], c[1]] for c in cells)})
        if start in cells:
            continue
        if i in locked_rooms or rng.random() < loot_chance:
            cell = take(cells)
            if cell:
                loot.append(mark(cell, room=i, tier="rare" if i in locked_rooms else "common"))
        wanted = int(len(cells) * enemy_density + rng.random()) if enemy_density > 0 else 0
        for _ in range(wanted):
            cell = take({c for c in cells if depth.get(c, 0) > ENEMY_SAFE_STEPS})
            if cell:
                enemies.append(mark(cell, room=i))
    if exit_cell is not None:
        triggers.append(dict(mark(exit_cell), type="level_exit"))
    doors = []
    for lock in locks:
        ways = []
        for edge in sorted(lock["edges"], key=sorted):
            a, b = sorted(edge, key=lambda c: c in room_cells[lock["room"]])      # a outside, b inside
            pa, pb = pos(a), pos(b)
            ways.append({"floor": a[2], "from": [a[0], a[1]], "to": [b[0], b[1]], "pos": [round((u + v) / 2, 4) for u, v in zip(pa, pb)],
                         "dir": [b[0] - a[0], a[1] - b[1]]})
        doors.append({"id": lock["id"], "room": lock["room"], "required_for_exit": lock["required"], "doors": ways})
    return {
        "player_spawn": mark(start),
        "enemy_spawns": enemies,
        "loot": loot,
        "keys": [mark(l["key_cell"], opens=l["id"]) for l in locks],
        "locks": doors,
        "triggers": triggers,
        "exit_reachable": exit_cell is None or exit_cell in solve_locks(graph, start, locks)[0],
    }
