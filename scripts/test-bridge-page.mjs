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

const visit = new BridgePage(page.room);
visit.cards = [{...irc}];
visit.updateFocus(cx);
const original = visit.cards[0].focus.channel.handle;
original.active = true;
visit.cards = [{...irc, channel:{...irc.channel, name:"Orchard"}}];
assert.equal(visit.updateFocus(cx), false);
assert.equal(visit.cards[0].focus.channel.handle, original);
visit.cards = [{...irc, channel:{name:"Orchard", url:"https://example.org/new"}}];
assert.equal(visit.updateFocus(cx), true);
assert.ok(original.released);
assert.notEqual(visit.cards[0].focus.channel.handle, original);
assert.ok(!visit.cards[0].focus.channel.handle.is_focused());
visit.release();
console.log("PASS: changing a label kept focus. Retargeting the same label retired its handle.");

const short = new BridgePage(page.room);
short.cards = [{...irc}];
short.updateFocus(cx);
const link = short.cards[0].focus.channel;
link.index = 1;
const reveals = [];
let offset = 0;
const scroll = {
  offset:() => ({y:offset}), scroll_to_item:i => reveals.push(i),
  viewport_size:() => ({height:100}), content_size:() => ({height:offset + 100.00001}),
};
const view = {notify() {}};
const layout = () => short.layout(8, scroll);
const resize = (part, height) => layout().measure(part)({height}, view);
resize("panel", 100);
resize(0, Math.fround(68.8));
resize(1, Math.fround(23.2)); // flush with the bottom at fractional scale
link.handle.active = true;
const {measure: change} = layout();
change(0)({height:90}, view);
change(1)({height:34}, view);
assert.deepEqual(reveals, [1]);
offset = 32;
resize("panel", 80);
assert.deepEqual(reveals, [1, 1]);
offset = 0; // Scrolled back to the top with focus still on the link.
resize(0, 120);
layout().track(link, 2);
layout().track(link, 1);
assert.deepEqual(reveals, [1, 1]);
offset = 82;
layout().track(link, 2);
assert.deepEqual(reveals, [1, 1, 2]);
layout().track(link, 1);
const pending = layout().measure(0);
short.release();
pending({height:140}, view);
assert.deepEqual(reveals, [1, 1, 2]);
console.log("PASS: a taller preceding row and a shorter panel followed visible focus only on the current visit.");

// Widening unwraps an earlier row. GPUI clamps the scroll offset before
// reporting the new height, so only the pre-layout offset identifies intent.
for (const [before, current, height, expected] of [
  [196, 132, 32, [1]], [296, 196, 32, []], // clamped
  [0, 196, 32, [1]], // pending reveal finished
  [208, 208, 130, [1]], [218, 218, 130, []], // oversized link, then scrolled
]) {
  const wide = new BridgePage(page.room);
  wide.cards = [{...irc}];
  wide.updateFocus(cx);
  const channel = wide.cards[0].focus.channel;
  channel.index = 1;
  channel.handle.active = true;
  wide.heights = {0:200, 1:height, 2:500, panel:100};
  offset = before;
  reveals.length = 0;
  const unwrap = wide.layout(8, scroll).measure(0);
  offset = current;
  unwrap({height:20}, view);
  assert.deepEqual(reveals, expected);
  wide.release();
}
console.log("PASS: widening followed only the link visible before GPUI clamped the offset.");
