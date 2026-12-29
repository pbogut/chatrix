"""Measure the painted rules and date text independently of DOM and AT-SPI boxes."""
import subprocess
from typing import NamedTuple


class Date(NamedTuple):
    y: int
    start: int
    left_end: int
    right_start: int
    end: int
    left: int
    right: int
    top: int
    bottom: int

    def offsets(self, read):
        # Element's room list can widen on return from 640.
        axis = (self.start + self.end) / 2
        return (self.y-read, self.left_end-axis, self.right_start-axis, self.left-axis,
                self.right-axis, self.top-self.y, self.bottom-self.y)


def measure(path, width, dark):
    data = subprocess.check_output(["magick", path, "-alpha", "off", "-depth", "8", "rgb:-"])
    assert len(data) == width * 740 * 3
    gray, green, bg, text = (bytes.fromhex(c) for c in (
        ("26282d", "007a62", "101317", "ebeef2") if dark else ("e1e6ec", "009b78", "ffffff", "1b1d22")))

    def pixel(x, y):
        i = 3 * (y*width + x)
        return data[i:i+3]

    def spans(color):
        for y in range(75, 640):
            if pixel(width-72, y) != color:
                continue
            xs = [x for x in range(455 if width == 1120 else 90, width-15) if pixel(x, y) == color]
            if len(xs) > 280:
                yield y, xs

    edge = next(x+1 for x in range(435, 454) if pixel(x, 270) == gray) if width == 1120 else 82
    dates = []
    for y, xs in spans(gray):
        left, right = max(zip(xs, xs[1:]), key=lambda p: p[1]-p[0])
        assert xs[0] == edge+18 and xs[-1] == width-33, (path, edge, xs[0], xs[-1])
        assert len(xs) == left+1-xs[0] + xs[-1]+1-right, (path, y)
        points = [(x, j) for j in range(y-12, y+17) for x in range(left+1, right)
                  if pixel(x, j) != green and abs(pixel(x, j)[1]-bg[1]) > 48]
        xx, yy = zip(*points)
        dates.append(Date(y, min(xs), left+1, right, max(xs)+1, min(xx), max(xx)+1, min(yy), max(yy)+1))
    line = []
    for y, xs in spans(green):
        assert len(xs) == xs[-1]+1-xs[0], (path, y)
        line.append((y, xs[0], xs[-1]+1))
    print(path.name, "date rules and ink", dates, "read", line, flush=True)
    assert len(dates) == 3 and len(line) == 2, (path, dates, line)
    assert line[1] == (line[0][0]+1, *line[0][1:])
    read, start, end = line[0]
    assert start in (edge+20, edge+21) and end == width-35
    full = dates[0]
    assert any(pixel(i, j) == text for i in range(full.left, full.right)
               for j in range(full.top, full.bottom)), path
    if read < dates[-1].y:
        return dates, read, None
    # Measure Cedar and Maple independently of their line boxes.
    def ink(y):
        return any(abs(pixel(x, y)[1]-bg[1]) > 48 for x in range(edge+82, edge+148))

    cedar = max(y for y in range(read-32, read) if ink(y) and not ink(y-1))
    maple = next(y for y in range(read+2, read+32) if ink(y))
    print("Cedar / Maple ink tops", cedar, maple, flush=True)
    return dates, read, maple-cedar


def pair(output, name):
    images = [output / f"{client}-{name}.png" for client in ("element", "chatrix")]
    subprocess.run(["magick", *images, "+append", output / f"pair-{name}.png"], check=True)
    return images


def compare(output, name, width):
    (reference, marker, gap), (actual, line, spacing) = [
        measure(path, width, not name.startswith("light")) for path in pair(output, name)]
    if name == "midnight":
        assert reference[1].y < marker < reference[2].y and actual[1].y < line < actual[2].y
    else:
        assert reference[2].y < marker and actual[2].y < line
        assert abs(gap-spacing) <= 2, (name, gap, spacing)
    assert abs(marker-line) <= 10
    for left, right in zip(reference, actual):
        assert abs(left.y-right.y) <= 14, (name, left, right)
        delta = [a-b for a, b in zip(left.offsets(marker), right.offsets(line))]
        assert abs(delta[0]) <= 5 and max(map(abs, delta[1:])) <= 2, (name, left, right, delta)
