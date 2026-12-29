// Each visit owns its cards and errors. A later sync can supersede a read
// even while the user stays on this tab.
export class BridgePage {
  constructor(room) {
    this.room = room;
    this.revision = null;
    this.focus = new Map();
    this.heights = {};
  }
  release() {
    for (const {handle} of this.focus.values()) handle.release();
    this.focus.clear();
  }
  // Follow a visible link through wrapping, image loads and panel resizes.
  // Keeping focus while scrolling away is intentional.
  layout(gap, scroll) {
    const sizes = this.heights;
    const before = scroll.offset().y;
    const tolerance = 0.5; // Fractional row heights can round just beyond an edge.
    let checked = false;
    const visible = index => {
      // A pending reveal can finish after render. Use the live offset unless
      // GPUI clamped it to a smaller range before reporting the new sizes.
      const offset = scroll.offset().y;
      const clamped = before > offset && offset + scroll.viewport_size().height >= scroll.content_size().height - tolerance;
      let top = -(clamped ? before : offset);
      for (let i = 0; i < index; i++) top += sizes[i] + gap;
      return top >= -tolerance && top + Math.min(sizes[index], sizes.panel) <= sizes.panel + tolerance;
    };
    return {
      track(target, index) {
        if (target.index !== index && target.handle.is_focused()) {
          checked = true;
          if (visible(target.index)) scroll.scroll_to_item(index);
        }
        target.index = index;
      },
      measure: part => ({height}, cx) => {
        // Check the old layout once. GPUI reveals against the new layout.
        if (!checked && sizes[part] != null && sizes[part] !== height) {
          checked = true;
          const target = [...this.focus.values()].find(({handle}) => handle.is_focused());
          if (target && visible(target.index)) {
            scroll.scroll_to_item(target.index);
            cx.notify();
          }
        }
        sizes[part] = height;
      },
    };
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
