"""Measure the picture and an off-centre green square in the open viewer."""
import re
import json
import subprocess


def zoom_and_pan(app, until):
    def bounds(color):
        frame = subprocess.check_output(["import", "-window", app.window, "png:-"], env=app.env)
        geometry = subprocess.check_output(["convert", "png:-", "-alpha", "off", "-fill", "black",
                                            "+opaque", color, "-format", "%@", "info:"], input=frame)
        return tuple(map(int, re.fullmatch(rb"(\d+)x(\d+)\+(\d+)\+(\d+)", geometry).groups()))

    def pointer(x, y, *action):
        app.xdo("mousemove", "--window", app.window, x, y, *action)

    def marker():
        w, h, x, y = bounds("#20bf60")
        return (round(x + w / 2), round(y + h / 2))

    until("720 px fitted image", lambda: bounds("#b75d29")[:2] == (720, 400))
    origin = marker()
    app.press_button("Zoom in")
    until("one zoom step", lambda: abs(bounds("#b75d29")[0] - 792) <= 1)
    app.press_button("Zoom out")
    until("zoom out restored original size", lambda: bounds("#b75d29")[0] == 720)
    pointer(*origin, "click", 4)
    until("wheel enlarged around the pointer", lambda: bounds("#b75d29")[0] > 725)
    assert all(abs(a - b) <= 2 for a, b in zip(marker(), origin)), (marker(), origin)
    pointer(*origin, "mousedown", 1, "mousemove", "--window", app.window, origin[0] + 85, origin[1] - 35, "mouseup", 1)
    until("drag translated the marker", lambda: all(abs(a - b) <= 2 for a, b in zip(marker(), (origin[0] + 85, origin[1] - 35))))
    pointer(origin[0] + 85, origin[1] - 35, "click", 1)
    until("click fitted the image again", lambda: bounds("#b75d29")[0] == 720 and marker() == origin)
    pointer(*origin, "click", 1)
    until("click magnified the fitted image", lambda: bounds("#b75d29")[0] > 800)
    app.press_button("Close image")
    app.see("GalleryDraft", left=440)
    app.xdo("type", "A")
    app.see("AGalleryDraft", left=440)
    x, y, width, height = json.loads(app.accessible_controls("--bounds", "Open image: Ochre"))
    pointer(x + width // 2, y + height // 2, "click", 1)
    until("reopening reset zoom and pan", lambda: bounds("#b75d29")[0] == 720 and marker() == origin)
    pointer(30, 170, "click", 1)
    app.see("AGalleryDraft", left=440)
    app.xdo("type", "B")
    app.see("ABGalleryDraft", left=440)
    app.press_button("Open image: Ochre")
    print("PASS: button zoom, pointer-anchored wheel zoom, drag, click to fit and magnify, backdrop close and a fresh fit on reopen.", flush=True)
    app.press_button("Rotate left")
    def green_quadrant(right, lower):
        w, h, x, y = bounds("#b75d29")
        mx, my = marker()
        return h > w and (mx > x + w / 2) == right and (my > y + h / 2) == lower
    until("90 degrees counterclockwise", lambda: green_quadrant(False, True))
    app.press_button("Rotate right")
    until("back in landscape", lambda: bounds("#b75d29")[0] == 720 and marker() == origin)
    app.press_button("Rotate right")
    until("90 degrees clockwise", lambda: green_quadrant(True, False))
    print("PASS: left and right rotation swapped the picture dimensions and moved its off-centre square to opposite corners.", flush=True)
