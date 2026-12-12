"""Move a read divider through a personal lazy list while it measures rows."""
import json
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(app, server, until):
    app.click("DM", left=70, right=438)
    app.button_bounds("Room info: Workshop DM")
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
import { timelineLength, timelineItem, timelineIndex } from "chatrix";
export default class Probe extends View {
  render() {
    const key = i => timelineItem(i)?.id ?? `missing-${i}`;
    return list("probe", timelineLength(), key, i => {
      const length = timelineLength(), row = timelineItem(i);
      if (!row) return div();
      // Re-read neighbours like a mod which groups adjacent events.
      for (let j = Math.max(0, i - 6); j < i; j++) timelineItem(j);
      if (timelineLength() !== length || key(i) !== row.id || timelineIndex(row.id) !== i) this.mixed = true;
      return div().id(row.id).h(24).role("status").accessibility_label(this.mixed ? "Mixed rows" : row.body)
        .child(row.body);
    }, {followTail:true}).size_full();
  }
}
""")
    layout = app.config / "layout.json"
    layout.write_text(layout.read_text().replace('"mod":"timeline"', '"mod":"frame-check"'))
    def statuses():
        return json.loads(app.accessible_controls("--status"))
    until("personal timeline", lambda: any(s.startswith("Welcome ") for s in statuses()))
    for i in range(40):
        message = api(path + "send/m.room.message/leaf" + str(i), {"msgtype":"m.text", "body":f"Leaf{i}"}, "PUT", peer)
        if i % 2:
            api(path + "read_markers", {"m.fully_read":message["event_id"]}, token=session["access_token"])
    def settled():
        labels = statuses()
        assert "Mixed rows" not in labels, labels
        return "Leaf39" in labels and "Read up to here" not in labels
    until("final timeline without a stale divider", settled)
    print("PASS: a personal lazy timeline received 40 messages and 20 marker updates. Each measured row kept its ID, index and list length.", flush=True)
