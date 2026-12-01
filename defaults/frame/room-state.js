import { div } from "gpui-kit";
import { InputState } from "gpui-base";
import { perform } from "account";

// Keep raw events in the app-owned dialog. Fetch only the event the user opens.
export class RoomState {
  constructor(room) {
    this.room = room;
    this.query = InputState.new({placeholder:"Filter by type or state key"});
    this.query.on("change", (_, cx) => { this.limit = 40; cx.notify(); });
    this.limit = 40;
    this.showEmpty = true;
    this.history = [];
  }
  load(cx, action, id) {
    if (this.busy) return;
    this.busy = true; this.error = ""; cx.notify();
    cx.spawn(async cx => {
      try {
        if (action === "exploreRoomState") {
          this.types = await perform(action, this.room);
          this.selectType(null);
        } else {
          const event = await perform(action, this.room, id);
          if (event.type !== this.type || event.state_key !== this.key) throw new Error("Event does not match the selected state key");
          this.history.push(event);
        }
      } catch (e) { this.error = String(e.message || e); }
      this.busy = false; cx.notify();
    });
  }
  selectType(type) {
    this.type = type; this.history = []; this.limit = 40;
    this.query.set_value(""); this.error = "";
  }
  openKey(key, cx) {
    this.key = key;
    this.load(cx, "readStateSource", this.types[this.type][key].id);
  }
  render(page, button, label, field, close) {
    page.child(div().font_semibold().child("Explore room state"))
      .child(button("back-tools", "Back to developer tools", close));
    if (this.busy) return page.child(label("Loading room state…"));
    if (this.error) page.child(label(this.error));
    const event = this.history[this.history.length - 1];
    if (event) {
      const source = JSON.stringify(event, null, 2);
      page.child(button("copy-state", "Copy state event", cx => cx.write_to_clipboard(source)))
        .child(button("back-state", this.history.length > 1 ? "Newer state event" : "Back to state keys",
          cx => { this.history.pop(); this.error = ""; cx.notify(); }));
      const previous = event.unsigned?.replaces_state;
      if (previous && !this.history.some(e => e.event_id === previous)) {
        page.child(button("previous-state", "Previous state event", cx => this.load(cx, "readStateSource", previous)));
      }
      return page.child(div().child(source));
    }
    if (!this.types || this.type == null) {
      page.child(button("refresh-state", "Refresh room state", cx => this.load(cx, "exploreRoomState")));
    } else {
      page.child(label("Event type: " + this.type))
        .child(button("back-types", "Back to event types", cx => { this.selectType(null); cx.notify(); }))
        .child(button("empty-state", "Show empty content: " + (this.showEmpty ? "on" : "off"),
          cx => { this.showEmpty = !this.showEmpty; cx.notify(); }));
    }
    if (!this.types) return page;
    page.child(field(this.type == null ? "Filter event types" : "Filter state keys", this.query));
    const query = this.query.value().toLowerCase();
    const entries = this.type == null ? this.types : this.types[this.type];
    const keys = Object.keys(entries).filter(k => k.toLowerCase().includes(query)
      && (this.type == null || this.showEmpty || !entries[k].empty));
    for (const key of keys.slice(0, this.limit)) {
      const title = key === "" ? "Empty state key" : key;
      page.child(button("state:" + key, title, cx => {
        if (this.type != null) this.openKey(key, cx);
        else {
          this.selectType(key);
          const keys = Object.keys(this.types[key]);
          if (keys.length === 1 && keys[0] === "") this.openKey("", cx);
          else cx.notify();
        }
      }));
    }
    if (!keys.length) page.child(label("No matches"));
    if (keys.length > this.limit) page.child(button("more-state", "Show more", cx => { this.limit += 40; cx.notify(); }));
    return page;
  }
}
