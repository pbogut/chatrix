"""Move a read divider through a personal lazy list while it measures rows."""
import json
import os
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(app, server, until):
    app.click("DM", left=70, right=438)
    app.button_bounds("Room info: Workshop DM")
    app.press_button("Room Options")
    app.press_button("Show message previews: off")
    session = app.session()["session"]
    def api(path, body, method="POST", token=None):
        headers = {"Content-Type":"application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = Request(server + "/_matrix/client/v3/" + path, json.dumps(body).encode(), headers, method=method)
        with urlopen(req, timeout=10) as response:
            return json.load(response)

    peer = api("login", {"type":"m.login.password", "identifier":{"type":"m.id.user", "user":"bob"},
                         "password":"chatrix-test-password"})["access_token"]
    path = "rooms/" + quote(app.selected(), safe="") + "/"
    personal = app.config / "mods" / "frame-check"
    personal.mkdir()
    (personal / "main.js").write_text("""
import { View, div, list } from "gpui-kit";
import { Button, v_flex } from "gpui-base";
import { timelineLength, timelineItem, timelineIndex, rooms, selectedRoom, selectRoom } from "chatrix";
export default class Probe extends View {
  render() {
    const room = selectedRoom();
    const key = i => timelineItem(i)?.id ?? `missing-${i}`;
    const all = rooms(), preview = all.find(r => r.id === room)?.preview;
    const next = all.find(r => r.id !== room && ["Workshop DM", "Encrypted workshop"].includes(r.name));
    return v_flex().size_full().role("status").accessibility_label(`Preview: ${preview}`)
      .when(!!this.overlap, el => el.child(div().role("status").accessibility_label("Switched during layout")))
      .child(Button.new("switch").accessibility_label("Switch to " + next.name).h(32)
        .on_click((_, cx) => { this.switching = room; selectRoom(next.id); cx.notify(); }).child(next.name))
      .child(list("probe-" + room, timelineLength(), key, i => {
      const length = timelineLength(), row = timelineItem(i);
      if (!row) return div();
      // Slow one measurement so the backend can finish a room change between
      // two reads in the same frame.
      if (this.switching === room) {
        this.switching = null;
        const end = Date.now() + 150;
        while (selectedRoom() === room && Date.now() < end) timelineIndex(row.id);
        if (selectedRoom() !== room) {
          this.overlap = true;
          if (timelineItem(i)?.id !== row.id) this.mixed = true;
        }
      }
      // Re-read neighbours like a mod which groups adjacent events.
      for (let j = Math.max(0, i - 6); j < i; j++) timelineItem(j);
      if (timelineLength() !== length || key(i) !== row.id || timelineIndex(row.id) !== i) this.mixed = true;
      return div().id(row.id).h(24).role("status").accessibility_label(this.mixed ? "Mixed rows" : row.body)
        .child(row.body);
    }, {followTail:true}).flex_1().min_h(0));
  }
}
""")
    layout = app.config / "layout.json"
    layout.write_text(layout.read_text().replace('"mod":"timeline"', '"mod":"frame-check"'))
    def statuses():
        return json.loads(app.accessible_controls("--status"))
    until("personal timeline", lambda: any(s.startswith("Welcome ") for s in statuses()))
    for i in range(40):
        body = "Foxglove" if i == 39 else f"Leaf{i}"
        message = api(path + "send/m.room.message/leaf" + str(i), {"msgtype":"m.text", "body":body}, "PUT", peer)
        if i % 2:
            api(path + "read_markers", {"m.fully_read":message["event_id"]}, token=session["access_token"])
    def settled():
        labels = statuses()
        assert "Mixed rows" not in labels, labels
        return "Foxglove" in labels and "Read up to here" not in labels
    until("final timeline without a stale divider", settled)
    print("PASS: a personal lazy timeline received 40 messages and 20 marker updates. Each measured row kept its ID, index and list length.", flush=True)
    until("sidebar caught up with the timeline", lambda: "Preview: Foxglove" in statuses())
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/preview.png")
    print("PASS: after the read-marker updates rebuilt the room list, the DM preview showed the final message Foxglove.", flush=True)
    for name in ["Encrypted workshop", "Workshop DM"] * 3:
        app.press_button("Switch to " + name)
        app.button_bounds("Room info: " + name)
        labels = until("new timeline in " + name, lambda: (s := statuses()) and
                       ("Mixed rows" in s or ("Foxglove" in s) == (name == "Workshop DM")) and s)
        assert "Mixed rows" not in labels, labels
    assert "Switched during layout" in labels, labels
    print("PASS: switching rooms during lazy measurement kept every read in its original frame.", flush=True)
