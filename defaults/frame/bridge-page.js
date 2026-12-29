// Each visit owns its cards and errors. A later sync can supersede a read
// even while the user stays on this tab.
export class BridgePage {
  constructor(room) {
    this.room = room;
    this.revision = null;
    this.focus = new Map();
  }
  release() {
    for (const {handle} of this.focus.values()) handle.release();
    this.focus.clear();
  }
  async read(revision, perform) {
    this.revision = revision;
    this.loading = true;
    try {
      const cards = await perform("bridgeCards", this.room);
      if (revision !== this.revision) return;
      this.cards = cards;
      this.error = null;
    } catch (e) {
      if (revision !== this.revision) return;
      this.cards = null;
      this.error = String(e);
    } finally {
      if (revision === this.revision) this.loading = false;
    }
  }
  // An insertion can move a card, and a replacement can retarget its links.
  updateFocus(cx) {
    const next = new Map();
    for (const card of this.cards || []) {
      card.focus = {};
      for (const role of ["channel", "network", "manager", "creator"]) {
        const target = role === "channel" || role === "network" ? card[role]?.url : card[role];
        if (!target) continue;
        const key = JSON.stringify([card.key, role, target]);
        const action = this.focus.get(key) ?? {handle:cx.focus_handle()};
        this.focus.delete(key);
        next.set(key, action);
        card.focus[role] = action;
      }
    }
    const removed = [...this.focus.values()].some(({handle}) => handle.is_focused());
    this.release();
    this.focus = next;
    return removed;
  }
}
