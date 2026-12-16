import { canShowSearchMessage, deviceSearchEnabled, searchMessages } from "chatrix";

// Each source has its own continuation. Keep unshown hits so the next page
// starts with the newest remaining event, whichever source returned it.
export class GlobalSearch {
  constructor(query, deviceOnly) {
    this.query = query;
    const sources = deviceOnly ? ["device"] : deviceSearchEnabled() ? ["server", "device"] : ["server"];
    this.sources = sources.map(name => ({
      name, next:"", pending:[], error:"",
    }));
    this.items = [];
    this.seen = new Set();
  }
  hasMore() {
    return this.sources.some(s => s.next !== null || s.pending.some(hit => !this.seen.has(hit.id)));
  }
  visibleItems(rooms) {
    // A second device can change visibility after we fetched this page.
    const visible = row => row && rooms.has(row.room) && canShowSearchMessage(row.room, row.sender, row.id);
    return this.items.filter(visible).map(hit => ({
      ...hit,
      before:visible(hit.before) ? hit.before : null,
      after:visible(hit.after) ? hit.after : null,
    }));
  }
  async load(active, t) {
    const limit = this.items.length + 20;
    for (const source of this.sources) source.error = "";
    while (this.items.length < limit && active()) {
      await Promise.all(this.sources.map(async source => {
        if (source.pending.length || source.next === null || source.error) return;
        try {
          const page = await searchMessages(this.query, source.next, source.name);
          source.pending = page.items;
          source.next = page.next === source.next ? null : page.next;
        } catch (error) {
          source.error = t(source.name === "server" ? "Homeserver" : "On this device") + ": " + String(error);
        }
      }));
      if (!active()) return;
      const available = this.sources.filter(s => s.pending.length);
      if (!available.length) {
        if (this.sources.some(s => !s.error && s.next !== null)) continue;
        break;
      }
      const newest = available.reduce((a, b) => a.pending[0].timestamp >= b.pending[0].timestamp ? a : b);
      const hit = newest.pending.shift();
      if (!this.seen.has(hit.id)) {
        this.items.push(hit);
        this.seen.add(hit.id);
      }
    }
    // A source retried after an error can fill in hits newer than the last page.
    this.items.sort((a, b) => b.timestamp - a.timestamp);
    return this.sources.map(s => s.error).filter(Boolean).join("\n");
  }
}
