// The SDK reads local room state, so control completion order without a server.
import assert from "node:assert/strict";
import { BridgePage } from "../defaults/frame/bridge-page.js";

const page = new BridgePage("!dm:example.org");
const stale = Promise.withResolvers(), failed = Promise.withResolvers();
const first = page.read(1, () => stale.promise);
const second = page.read(2, () => failed.promise);
await page.read(3, (action, room) => {
  assert.equal(action, "bridgeCards");
  assert.equal(room, "!dm:example.org");
  return ["Grove"];
});
stale.resolve(["Atrium"]);
failed.reject(new Error("late error"));
await Promise.all([first, second]);
assert.deepEqual(page.cards, ["Grove"]);
assert.equal(page.error, null);

await page.read(4, () => { throw new Error("offline"); });
assert.match(page.error, /offline/);
assert.equal(page.cards, null);
await page.read(4, () => []);
assert.deepEqual(page.cards, []);
assert.equal(page.error, null);
console.log("PASS: stale cards and errors ignored. A failed refresh cleared the links and retry recovered.");

const cx = {focus_handle: () => ({
  is_focused() { return this.active; },
  release() { this.released = true; },
})};
const irc = {key:"irc", manager:"@alice:example.org", channel:{url:"https://example.org/"}};
page.cards = [{...irc}];
assert.equal(page.updateFocus(cx), false);
const {handle} = page.cards[0].focus.channel;
handle.active = true;
page.cards = [{key:"dm", manager:irc.manager}, {...irc}];
assert.equal(page.updateFocus(cx), false);
assert.equal(page.cards[1].focus.channel.handle, handle);
assert.ok(!handle.released);
page.cards = [{...irc, channel:{url:null}}];
assert.equal(page.updateFocus(cx), true);
assert.equal(page.cards[0].focus.channel, undefined);
assert.ok(handle.released);
page.release();
assert.ok(page.cards[0].focus.manager.handle.released);
console.log("PASS: focus followed the same link after insertion and detected its removal.");
