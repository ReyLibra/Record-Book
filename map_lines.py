"""The lines behind the pages: heights on a map, 2640 x 1500 pixels of them (look draws them), and somewhat past its edges.

The land is a valley, two peaks and rolling terrain in turn. On the way from one to the next each line glides: map_changes.py has
where its points go in every one of STEPS steps (made by following the lines through the land as it changes), and Map puts them
anywhere between two steps. Where lines part or join, some go and others come in the middle of a step: both are led to the same
place for that moment, so that no line is ever broken or seen twice. Only what has nothing to become (a hilltop that sinks away)
fades. That file is large, and read when the lines
are first drawn."""

import base64
import struct
import zlib
from array import array
from itertools import accumulate, repeat
from operator import add

WIDE, HIGH = 2640, 1500
UNIT = 4  # the points are in quarters of a pixel
SHAPES, STEPS = 3, 120
STAYS, GOES, COMES = range(3)


def _numbers(data):
    """(their lower bytes come first, then the upper ones: that packs smaller)"""
    both = bytearray(len(data))
    both[::2], both[1::2] = data[:len(data) // 2], data[len(data) // 2:]
    return array("h", both)


class Map:
    """The lines at any moment of the changes. It's quick for one moment after the other, not for going back."""

    def __init__(self):
        self._change = self._step = None

    def lines(self, moment):
        """(which step it is, how far into it, 0-1, the lines in it). moment: 0 to SHAPES; a whole number is a shape.
        Each line: (STAYS, GOES or COMES, all x, all y, how far they go in this step across, and down, its stretches as [(where its
        points start and end, whether another line is there too)] if it doesn't stay, the area it stays in as its left, right, top
        and bottom)."""
        change = int(moment)
        part = (moment - change) * STEPS
        step = min(int(part), STEPS - 1)
        if change != self._change or step < self._step:
            self._open(change)
        while self._step < step:
            self._go_on()
        share = part - step
        return (change, step), share, self._moving

    def _open(self, change):
        import map_changes

        data = zlib.decompress(base64.b64decode(map_changes.PACKED[change]))
        heads, self._new, self._moves = struct.unpack_from("<3i", data)
        numbers, moves = _numbers(data[12:]), heads + 2 * self._new
        self._heads, self._points, self._by = numbers[:heads], numbers[heads:moves], numbers[moves:]
        self._stretches = iter(_numbers(zlib.decompress(base64.b64decode(map_changes.STRETCHES[change]))))
        self._change, self._step = change, -1
        self._at = 1 + 2 * self._heads[0]  # in _heads, past the lines it starts with
        self._point = self._move = 0  # how many of both are used up
        self._moving = [(STAYS, *line, repeat(0), repeat(0)) for line in map(self._new_line, self._heads[2:self._at:2])]
        self._go_on()

    def _new_line(self, points):
        a, b = self._point, self._point + self._new
        self._point += points
        return list(accumulate(self._points[a:a + points])), list(accumulate(self._points[b:b + points]))

    def _go_on(self):
        """To the next step: the lines are where they were heading."""
        now = iter([([x + d for x, d in zip(xs, across)], [y + d for y, d in zip(ys, down)])
                    for kind, xs, ys, across, down, *_ in self._moving if kind != GOES])
        self._moving, count = [], self._heads[self._at]
        for at in range(self._at + 1, self._at + 1 + 2 * count, 2):
            kind, points = self._heads[at], self._heads[at + 1]
            if kind == COMES:
                xs, ys = self._new_line(points)
            else:
                xs, ys = next(now)
            stretches, start = [], 0
            if kind != STAYS:
                for _ in range(next(self._stretches)):
                    long = next(self._stretches)  # (under 0: nothing else is there)
                    stretches.append((start, start + abs(long) + 1, long > 0))
                    start += abs(long)
            a, b = self._move, self._move + self._moves
            across, down = self._by[a:a + points], self._by[b:b + points]
            there = list(map(add, xs, across)), list(map(add, ys, down))
            self._moving.append((kind, xs, ys, across, down, stretches,
                                 min(*xs, *there[0]), max(*xs, *there[0]), min(*ys, *there[1]), max(*ys, *there[1])))
            self._move += points
        self._at += 1 + 2 * count
        self._step += 1
