import { View, div, list, svg } from "gpui-kit";
import { translator } from "./language.js";
import { deviceSearchEnabled, isGuest, openSettings, roomCreationPolicy, roomListPage, selectedRoomEncrypted } from "chatrix";
import { RoomPreview } from "./room-preview.js";
import { messageReceipts, ReaderMenu } from "./receipts.js";
import { openForward, openMessageEdits } from "chatrix";
import { continuesMessage, dateDivider, editedMarker, eventClock } from "./timestamp.js";
import { v_flex, h_flex, Button, Scrollbar, Input, InputState, Textarea, TextareaState, TextView } from "gpui-base";
import { rooms, members, selectedRoom, connection, readThrough, readMarkerRow, readMarkerPosition, advanceReadMarker, timelineLength, timelineItem, timelineIndex, loadEarlier, thumbnail, contactLabel, openProfile, presentation,
  replyTo, replyInThread, editText, toggleReaction, redactMessage, messageLink, retryMessage, retryReactions, cancelMessage, setMessagePinned, reportMessage, setIgnored, voteInPoll, endPoll, downloadAttachment, mediaPreviewVisible,
  mediaPreviewOverride, setMediaPreview, revealPolicyMessage, reportNotice, roomSearchRequest, showRoomSearch, searchRoomHistory, openTimelineEvent, openReadMarker, dismissReadMarker, loadEarlierHistory, timelineNavigation, loadLaterHistory, returnToLive } from "chatrix";
import { avatarFallback, roomSearchInitialQuery } from "chatrix";
import { GlobalSearch } from "./global-search.js";
import { Spoilers, messageSummary, plainMessage } from "./spoilers.js";
import { LinkPreviews } from "./link-previews.js";
import { Effects } from "./effects.js";
import { PinnedWidgets } from "./widgets.js";
import { roomEffects, roomWidgets, messageEditDraft, setMessageEditDraft, takeMessageEditFocus, reportTimelineViewport } from "chatrix";
import { bindEditKeys, editKey } from "./edit-navigation.js";
import { openImage, openRoomAvatar, openMatrixLink, takeMessageMenuRequest } from "chatrix";
import { formatTimestamp, typingUsers, threadActivity, openThread } from "chatrix";
import { linkPreviews, setLinkPreviewsHidden } from "chatrix";
import { avatar, addPhotoButton, senderAvatar, senderName } from "./avatar.js";
import { timelinePicture } from "./picture.js";
import { Home } from "./home.js";
import { InviteForm } from "./invite.js";
import { EmojiChoices, ReactionPicker, activateReaction } from "./emoji.js";
import { immediateAction, messageActions, messageFooter, messageTools, MessageToolFocus, verificationCard } from "./message-tools.js";
import { descendantsOf } from "./spaces.js";
import { audioControl, seekWithArrow, VideoPlayer } from "./audio.js";
import { encryptionWarning, mapLink, mapUrl } from "./share.js";
import { MentionCompletion, roomTokens } from "./mentions.js";
import { activatePollVote, pollCard, voteChoices } from "./poll.js";
import { quotedSelection } from "./format.js";
import { toggleAudio, showRoomPanel, hasRoomPanel, selectedSpace, openRoomSettings, setIrcDisplayNameWidth, insertComposerText, focusComposer, openMessageShare, openMessageSource } from "chatrix";
import { pinnedPreviews, roomPanel, closeRoomPanel } from "chatrix";

const ircGap = 5, ircAvatar = 14, rowPadding = 16;

// The API returns newest first. Read down to the newest group at the bottom.
function searchRows(hits) {
  const matches = new Map(hits.map(hit => [hit.id, hit]));
  const groups = [];
  const lastGroup = new Map();
  for (let i = hits.length - 1; i >= 0; i--) {
    const hit = hits[i], span = [hit.before, hit, hit.after].filter(Boolean);
    let group = lastGroup.get(hit.room);
    if (!group || !span.some(row => group.ids.has(row.id))) {
      group = {ids:new Set(), rows:[]};
      lastGroup.set(hit.room, group);
      groups.push(group);
    }
    group.newest = i;
    for (const row of span) {
      if (group.ids.has(row.id)) continue;
      group.ids.add(row.id);
      const match = matches.get(row.id);
      group.rows.push({...(match || row), room:hit.room, match:!!match, message:!row.stateEventType, start:!group.rows.length});
    }
  }
  return groups.sort((a, b) => b.newest - a.newest).flatMap(group => group.rows);
}

function typingIndicator(ids, member, {colors, fontDelta, compact}, t, chatCard) {
  const people = ids.map(id => {
    const person = member(id);
    return {id, name:contactLabel(id) || person?.name || id, avatar:person?.avatar};
  }).sort((a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase()) || a.id.localeCompare(b.id));
  const shown = people.length > 3 ? people.slice(0, 2) : people;
  const more = people.length - shown.length;
  const names = shown.map(p => p.name);
  const label = more ? t("{names} and {count} others are typing …", {names:names.join(", "), count:more})
    : names.length === 1 ? t("{name} is typing …", {name:names[0]})
    : t("{names} and {last} are typing …", {names:names.slice(0, -1).join(", "), last:names.at(-1)});
  const face = (el, i) => el.absolute().left(i * 14).w(26).h(26).rounded(13).border(1)
    .border_color(colors.background).items_center().justify_center();
  return h_flex().flex_none().items_center().pt(compact || chatCard ? 4 : 18).pr(16)
    .child(h_flex().w(chatCard ? Math.max(48, 12 + 14 * (Math.min(3, people.length) + 1)) : 82).flex_none().justify_center()
      .child(div().relative().h(26).w(26 + 14 * (Math.min(3, people.length) - 1))
        .children(shown.map((person, i) => face(Button.new("typing-" + person.id), i)
          .accessibility_label(t("View profile: {name}", {name:person.name})).tooltip(person.name)
          .cursor_pointer().focus(el => el.border_color(colors.accent))
          .on_click((_, cx) => cx.spawn(async () => { await openProfile(person.id); }))
          .child(avatar(person.avatar, person.name, person.id, 24))))
        .when(more > 0, el => el.child(face(h_flex(), shown.length).bg(colors.selected).text_size(12).child("+" + more)))))
    .child(div().role("status").accessibility_label(label).flex_1().min_w(0).truncate()
      .font_semibold().text_color(colors.muted).text_size(15 + fontDelta).child(label));
}

function threadSummary(row, member, level, narrow, {colors, fontDelta, useOnlyCurrentProfiles, lowBandwidth}, t) {
  const {count, latest} = row.threadSummary;
  const person = latest && member(latest.sender);
  const name = latest && (contactLabel(latest.sender) || (!useOnlyCurrentProfiles && latest.name) || person?.name || latest.sender);
  const picture = useOnlyCurrentProfiles ? person?.avatar : latest?.avatar ?? person?.avatar;
  const replies = t(count === 1 ? "1 reply" : "{count} replies", {count});
  const label = t("Open thread: {replies}", {replies}) + (latest ? `, ${name}: ${latest.body}` : "");
  const size = 13 + fontDelta;
  const active = el => el.border_color(colors.muted).text_color(colors.muted);
  return h_flex().mt(8).max_w_full().child(Button.new("thread-summary").item_action("open-thread:" + row.eventId)
    .accessibility_label(label).cursor_pointer().min_h(Math.max(40, size + 16))
    .relative().when(!narrow, el => el.min_w(267)).max_w(600).pl(12).pr(16).rounded(8).border(1)
    .bg(colors.eventCard).border_color(colors.eventCard).text_color("#00000000").items_center().justify_start()
    .hover(active).focus(active)
    .text_size(size).line_height(`${Math.max(24, size + 4)}px`)
    .child(div().relative().flex_none().w(24).h(24).child(svg("shipped/icons/threads.svg").size_full().text_color(colors.muted))
      .when(!!level, el => el.child(div().absolute().right(0).top(0).w(8).h(8).rounded(4)
        .bg(level === "highlight" ? colors.critical : level === "notification" ? colors.brand : colors.muted))))
    .child(div().flex_none().text_color(colors.muted).font_semibold().pl(8).pr(12).child(narrow ? String(count) : replies))
    .when(!!latest, el => el.child(div().flex_none().mr(8).child(avatar(lowBandwidth ? null : picture, name, latest.sender, 24)))
      .when(!narrow, b => b.child(div().min_w(0).text_color(colors.muted).truncate().font_semibold().child(name)))
      .child(div().id("latest-" + latest.body).min_w(0).ml(4).text_color(colors.muted).truncate().tooltip(latest.body).child(latest.body)))
    .child(div().absolute().right(0).w(16).h(24).child(svg("shipped/icons/chevron-right.svg").w(16).h(24))));
}

function offlineBanner({colors, fontDelta}, t) {
  const title = t("Connectivity to the server has been lost.");
  const detail = t("Sent messages will be stored until your connection has returned.");
  const guest = isGuest();
  return h_flex().id("connection-lost").role("status").accessibility_label(guest ? title : `${title} ${detail}`)
    .flex_none().items_start().border_t(1).border_color(colors.critical).px(17).py(16).gap(12)
    .child(svg("shipped/icons/alert-outline.svg").w(24).h(24).flex_none().text_color(colors.critical))
    .child(v_flex().flex_1().min_w(0).text_size(15 + fontDelta).line_height(`${Math.round(23 * (15 + fontDelta) / 15)}px`)
      .child(div().text_color(colors.critical).font_medium().child(title))
      .when(!guest, el => el.child(div().child(detail))));
}

function divider(row, prefs, t) {
  const {colors, fontDelta} = prefs;
  if (row.divider === "read") {
    return div().id(row.id).role("status").accessibility_label(t("Read up to here"))
      .ml(20).mr(35).h(2).bg(colors.readMarker);
  }
  const text = formatTimestamp(row.timestamp)?.dayLabel || row.body;
  return dateDivider(row.id, text, colors, fontDelta, prefs).pl(18).pr(32);
}

const membershipText = {
  invite:"{sender} invited {target}", join:"{target} joined the room", leave:"{target} left the room",
  kick:"{sender} removed {target}", ban:"{sender} banned", unban:"{sender} unbanned {target}",
  reject:"{target} rejected the invitation", revoke:"{sender} withdrew {target}'s invitation",
};

function pinBanner(pins, index, {colors, fontDelta}, t, activate) {
  const count = pins.length;
  const label = t(index === count - 1 ? "View the pinned message in the timeline and the newest pinned message here"
    : "View the pinned message in the timeline and the next oldest pinned message here");
  const open = roomPanel() === "pins";
  const toggle = t(open ? "Close list" : "View all");
  const first = index - index % 3;
  const size = 13 + fontDelta;
  const height = Math.max(20, Math.round(20 * size / 13));
  return h_flex().flex_none().items_center().gap(16).px(16).h(height * 2 + 24)
    .border_b(1).border_color(colors.border).text_size(size).line_height(`${height}px`)
    .child(Button.new("pin-banner").accessibility_label(label)
      .min_w(0).flex_1().h_full().px(6).items_center().justify_start().gap(8).cursor_pointer()
      .focus(el => el.bg(colors.selected)).hover(el => el.bg(colors.eventCard))
      .on_click((_, cx) => activate(pins[index], cx))
      .child(v_flex().w(2).h(height * 2).flex_none().gap(2)
        .children(Array.from({length:Math.min(count, 3)}, (_, i) => div().flex_1()
          .when(first + i < count, el => el.bg(first + i === index ? colors.accent : colors.muted)))))
      .child(svg("shipped/icons/pin-solid.svg").w(20).h(20).flex_none().text_color(colors.muted))
      .child(v_flex().id("pin-" + pins[index].eventId + pins[index].body).min_w(0).flex_1().tooltip(pins[index].body)
        .when(count > 1, el => el.child(h_flex().h(height).items_center().gap(4).text_color(colors.accent)
          .child(div().font_semibold().flex_none().child(t("{index} of {count}", {index:index + 1, count})))
          .child(div().min_w(0).truncate().child(t("Pinned messages")))))
        .child(div().role("status").accessibility_label(pins[index].body).truncate()
          .line_height(`${height}px`).child(pins[index].body))))
    .when(count > 1 && hasRoomPanel(), el => el.child(Button.new("pin-list").accessibility_label(toggle)
      .cursor_pointer().flex_none().rounded(8).p(8).font_semibold().hover(b => b.bg(colors.eventCard))
      .focus(b => b.bg(colors.selected)).on_click(() => open ? closeRoomPanel() : showRoomPanel("pins")).child(toggle)));
}

function pinNotice({kind, eventId}, sender, t, colors) {
  const link = (action, label, text) => Button.new(action).item_action(action)
    .accessibility_label(t(label)).cursor_pointer().text_color(colors.text).font_semibold().underline()
    .max_w_full().focus(el => el.bg(colors.selected)).hover(el => el.text_color(colors.link)).child(t(text));
  const panel = hasRoomPanel();
  const all = text => panel ? link("open-pins", "See all pinned messages", text) : div().child(t(text));
  const line = h_flex().flex_wrap().items_center().min_w(0).gap(4);
  if (kind === "changed") return line
    .child(div().min_w(0).child(t("{sender} changed the", {sender}))).child(all("pinned messages"))
    .child(div().child(t("for the room.")));
  const added = kind === "pinned";
  return line.child(div().min_w(0).child(t(added ? "{sender} pinned" : "{sender} unpinned", {sender})))
    .child(link("pin-event:" + eventId, added ? "Go to pinned message" : "Go to unpinned message", "a message"))
    .child(div().child(t(added ? "to this room." : "from this room.")))
    .when(panel, el => el.child(t("See all")).child(all("pinned messages.")));
}

function stateNoticeContent(row, sender, currentName, t, colors, revealedBans) {
  if (row.pinChange) return pinNotice(row.pinChange, sender, t, colors);
  if (row.widgetChange) {
    const {name, kind} = row.widgetChange;
    const text = t({
      added:"{name} widget added by {sender}",
      modified:"{name} widget modified by {sender}",
      removed:"{name} widget removed by {sender}",
      layout:"{sender} has updated the room layout",
    }[kind], {name, sender});
    return div().role("status").accessibility_label(text).child(text);
  }
  if (row.thirdPartyInvite) {
    const {revoked, name} = row.thirdPartyInvite;
    const text = t(revoked ? "{sender} revoked the invitation for {target} to join the room."
      : "{sender} sent an invitation to {target} to join the room.", {sender, target:name || t("someone")});
    return div().role("status").accessibility_label(text).child(text);
  }
  if (row.stateEventType === "m.room.tombstone") return t("{sender} upgraded this room.", {sender});
  const change = row.membership;
  const template = membershipText[change?.kind];
  if (!template) return row.body.startsWith(row.sender + " ") ? sender + row.body.slice(row.sender.length) : sender + " · " + row.body;
  const target = change.target === row.sender ? sender :
    contactLabel(change.target) || currentName?.(change.target) || change.name || change.target;
  const reason = change.reason && ["kick", "ban", "leave", "reject", "revoke"].includes(change.kind) ? ": " + change.reason : "";
  if (change.kind !== "ban") return t(template, {sender, target}) + reason;
  const visible = revealedBans.has(row.id);
  const action = "ban-name:" + row.id;
  const label = visible ? t("Hide banned user: {target}", {target}) : t("Reveal banned user");
  return h_flex().flex_wrap().items_center().min_w(0)
    .child(div().min_w(0).child(t(template, {sender})))
    .child(Button.new(action).item_action(action).accessibility_label(label).tooltip(label)
      .cursor_pointer().max_w_full().ml(4).px(3).rounded(3).bg(colors.field)
      .focus(el => el.bg(colors.selected)).hover(el => el.underline())
      .child(div().min_w(0).child(visible ? target : t("a user"))))
    .when(!!reason, el => el.child(div().min_w(0).child(reason)));
}

function escape(text) {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function searchBody(row, pattern, colors, size) {
  // Match the masked plain preview, not its HTML entities or the original event.
  if (!row.match || !pattern) return row.body;
  let html = "", end = 0;
  for (const match of row.body.matchAll(pattern)) {
    html += escape(row.body.slice(end, match.index));
    html += `<mark color="${colors.brand}"><font color="#f4f6fa">${escape(match[0])}</font></mark>`;
    end = match.index + match[0].length;
  }
  if (!end) return row.body;
  html += escape(row.body.slice(end));
  return TextView.html("search-body-" + row.id, html.replace(/\n/g, "<br>"))
    .selectable(false).scrollable(false).text_color(colors.text).text_size(size);
}

function introDetail(room, creator, name, t) {
  const values = {room:`<strong>${escape(room.name)}</strong>`};
  if (room.direct) return t("This is the beginning of your direct message history with {room}.", values);
  const created = creator.own ? t("You created this room.") : t("{name} created this room.", {name:escape(name)});
  return created + " " + t("This is the start of {room}.", values);
}

function encryptionNotice(row, room, colors, fontDelta, t) {
  const warning = !row, unsupported = row?.encryptionChange === "unsupported";
  const title = warning ? t("End-to-end encryption isn't enabled") : unsupported ? row.body : t("Encryption enabled");
  let detail = t("Messages in this room are end-to-end encrypted. When people join, you can verify them in their profile. Click their picture to open it.");
  if (warning) detail = t("Messages in this private room are sent without encryption. This can happen when you invite someone by email.");
  else if (unsupported) detail = t("This room requested an encryption algorithm that Chatrix does not support.");
  else if (row.encryptionChange === "changed") detail = t("The room's encryption settings have changed.");
  else if (room?.dmPartner) {
    const peer = contactLabel(room.dmPartner) || members().find(m => m.id === room.dmPartner)?.name || room.dmPartner;
    detail = t("Messages here are end-to-end encrypted. Open {peer}'s profile to verify them.", {peer});
  }
  const alert = warning || unsupported;
  const enable = t("Enable encryption in settings");
  const detailHeight = `${Math.round(20 * (13 + fontDelta) / 13)}px`;
  return h_flex().w_full().max_w(600).items_start().gap(8).rounded(8).p(12).bg(colors.eventCard)
    .child(svg(alert ? "shipped/icons/alert.svg" : "shipped/icons/lock.svg").w(16).h(16).mt(4).flex_none()
      .text_color(alert ? colors.critical : colors.text))
    .child(v_flex().flex_1().min_w(0)
      .child(div().font_semibold().text_size(15 + fontDelta).line_height(`${Math.round(22 * (15 + fontDelta) / 15)}px`).child(title))
      .child(div().text_size(13 + fontDelta).line_height(detailHeight).child(detail))
      .when(warning && room.access.canEnableEncryption, el => el.child(Button.new("intro-enable").item_action("intro-enable")
        .accessibility_label(enable).justify_start().cursor_pointer().underline().font_semibold().text_size(13 + fontDelta).line_height(detailHeight)
        .focus(b => b.bg(colors.selected)).child(enable))));
}

// Only inspect the initial state events. The rest of the list remains lazy.
function creationGroup(count, expanded, reveal, t) {
  let start = 0;
  while (start < count && !timelineItem(start)?.sender) start++;
  const creator = timelineItem(start);
  if (creator?.stateEventType !== "m.room.create") return null;
  const joined = rooms(), room = joined.find(r => r.id === selectedRoom());
  if (!room) return null;
  const actions = new Map();
  const warnUnencrypted = room.access.encrypted === false && room.access.join !== "public"
    && roomCreationPolicy().expectsPrivateEncryption;
  if (!room.direct) {
    if (room.access.canEditTopic) actions.set("intro-topic", {label:t(room.topic ? "Edit topic" : "Add a topic")});
    const spaces = new Map(joined.filter(r => r.space).map(r => [r.id, r]));
    const space = spaces.get(selectedSpace());
    const inviteSpace = space?.canInvite && descendantsOf(space, spaces).has(room.id);
    if (inviteSpace) actions.set("intro-space", {label:t("Invite to {space}", {space:space.name}), target:space.id});
    if (room.canInvite) actions.set("intro-room", {label:t(inviteSpace ? "Invite to just this room" : "Invite to this room"), target:room.id});
  }
  const states = [], notices = [];
  let end = start + 1;
  for (; end < count; end++) {
    const item = timelineItem(end);
    if (!item?.stateEventType || item.sender !== creator.sender ||
        (item.stateEventType === "m.room.member" && !item.selfJoin) ||
        ["m.beacon_info", "org.matrix.msc3672.beacon_info"].includes(item.stateEventType)) break;
    if (item.encryptionChange) notices.push(end);
    else states.push(end);
  }
  const summary = "creation-summary:" + creator.id;
  const open = expanded || (reveal !== null && states.includes(reveal));
  const invites = [...actions].filter(([, action]) => action.target);
  const entries = [...notices, ...(warnUnencrypted ? ["intro-encryption"] : []), start,
    ...(actions.has("intro-topic") ? ["intro-topic"] : []), ...(invites.length ? ["intro-invites"] : []),
    ...(states.length ? [summary] : []), ...(open ? states : [])];
  return {
    start, end, creator, summary, open, room, actions, invites,
    offset: entries.length - (end - start),
    at(i) {
      if (i < start) return i;
      if (i < start + entries.length) return entries[i - start];
      return i - this.offset;
    },
    position(i) {
      if (i === null || i < start) return i;
      if (i >= end) return i + this.offset;
      const found = entries.indexOf(i);
      return start + (found < 0 ? entries.indexOf(summary) : found);
    },
  };
}

export default class Timeline extends View {
  init(_, cx) {
    this.effects = cx.new(Effects);
    this.widgetBar = new PinnedWidgets(cx);
    this.readers = new ReaderMenu(cx);
    this.homeFocus = cx.focus_handle();
    bindEditKeys(cx, "ChatrixMessageEdit", true);
    cx.bind_keys([{keystroke:"escape", action:"cancel-message-edit", context:"ChatrixMessageEdit > Input"}]);
    this.video = new VideoPlayer();
    this.input = InputState.new({placeholder: "Enter text…"});
    this.replyMentions = new MentionCompletion(this.input, cx, true);
    this.input.on("submit", (_, cx) => {
      if (!["Reply", "Thread"].includes(this.mode) || !this.replyMentions.complete()) this.submit(cx);
    });
    // A single-line input strips newlines, invalidating every token after them.
    this.editInput = TextareaState.new({rows:2, placeholder:"Edit message…"});
    this.editMentions = new MentionCompletion(this.editInput, cx, true);
    this.editInput.set_submit_on_enter(true);
    this.editInput.on("change", () => {
      if (this.mode === "Edit" && this.target && selectedRoom() === this.room) {
        this.editMentions.saveEdit(this.room);
      }
    });
    this.editInput.on("submit", (event, cx) => {
      if (event.shift || this.mode !== "Edit" || this.editMentions.complete()) return;
      if (!event.secondary && presentation().ctrlEnterToSend) this.editInput.replace("\n");
      else this.submit(cx);
    });
    this.reactionPicker = new ReactionPicker(cx);
    this.toolFocus = new MessageToolFocus(cx, "RoomMessageOptions");
    this.reactionChoices = new EmojiChoices((emoji, cx) => {
      if (this.mode === "React" && !this.busy) { this.input.set_value(emoji); this.submit(cx); }
    }, cx);
    this.searchFocus = cx.focus_handle();
    cx.bind_keys(["up", "down", "home", "end"].map(keystroke =>
      ({keystroke, action:"result-" + keystroke, context:"ChatrixSearchResults"})));
    cx.bind_keys(["up", "down"].map(keystroke =>
      ({keystroke, action:"query-" + keystroke, context:"ChatrixSearchQuery > Input"})));
    this.query = InputState.new({});
    this.query.on("change", (_, cx) => {
      this.hoveredResult = this.focusedResult = null;
      this.globalResults = null; this.searchError = ""; cx.notify();
    });
    this.query.on("submit", (_, cx) => { if (this.allRooms) this.searchAll(cx, false); });
  }
  submit(cx) {
    const { room, target, mode } = this;
    if (this.busy || !target || !mode) return;
    const actions = {Reply: replyTo, Thread: replyInThread, React: toggleReaction,
      Remove: redactMessage, Report: reportMessage, Retry: retryMessage, Cancel: cancelMessage, "Copy link": messageLink, "End poll": endPoll,
      Pin: () => setMessagePinned(room, this.eventId, true), Unpin: () => setMessagePinned(room, this.eventId, false)};
    const input = mode === "Edit" ? this.editInput : this.input;
    const value = input.value(), action = actions[mode];
    const positions = mode === "Edit" ? this.editMentions.editTokens()
      : ["Reply", "Thread"].includes(mode) ? roomTokens(input) : null;
    // A timeline rebuild can move this event before the next render.
    if (mode === "Edit" && (!positions || messageEditDraft()?.rowId !== target)) return;
    const pendingEdit = mode === "Edit" && editText(room, target, value, presentation().markdown, positions, this.eventId);
    const ignore = mode === "Report" && this.ignoreSender;
    this.busy = true; this.error = ""; cx.notify();
    cx.spawn(async cx => {
      try {
        const args = [room, target];
        if (!["Retry", "Cancel", "Copy link", "End poll"].includes(mode)) args.push(value);
        if (positions) args.push(presentation().markdown, positions);
        const result = await (pendingEdit || action(...args));
        if (mode === "Copy link") cx.write_to_clipboard(result);
        if (mode === "Report") {
          this.mode = "Reported";
          if (ignore) await setIgnored(ignore, true);
          return;
        }
        if (this.target === target && (mode !== "Edit" || !messageEditDraft())) this.target = null;
      } catch (e) { this.error = String(e); }
      finally { this.busy = false; cx.notify(); }
    });
  }
  choose(r, name, cx) {
    if (isGuest() && name !== "Copy link") { openSettings("register"); return; }
    if (name === "Forward") {
      this.target = null; cx.notify();
      return openForward(this.room, r.id);
    }
    // Closing the menu resumes the unfinished edit, including recovery.
    if (name === "Edit" && messageEditDraft()) {
      this.target = null; cx.notify(); return;
    }
    this.mode = name; this.eventId = r.eventId; this.error = "";
    this.ignoreSender = null;
    if (name === "Edit") {
      const text = r.editBody ?? r.body;
      this.editMentions.openEdit(r.eventId, text, r.roomMentions);
      setMessageEditDraft(this.room, r.eventId, text, null, r.roomMentions);
      this.editInput.focus();
    } else this.input.set_value(name === "React" ? "👍" : "");
    if (["Reply", "Thread"].includes(name)) this.input.focus();
    if (name === "React") this.reactionChoices.start(cx);
    if (name === "Copy link" || name === "Retry") this.submit(cx);
    cx.notify();
  }
  actions(r, colors, t, cx) {
    const replying = this.mode === "Reply" || this.mode === "Thread";
    const warn = replying && selectedRoomEncrypted() === false;
    const hint = this.mode === "Thread" ? (warn ? "Reply to unencrypted thread…" : "Reply to thread…")
      : this.mode === "Reply" ? (warn ? "Send an unencrypted reply…" : "Send a reply…") : "Enter text…";
    this.input.set_placeholder(t(hint));
    const button = (title, action) => Button.new("action-" + title).accessibility_label(title).cursor_pointer().p(5)
      .bg(colors.field).hover(el => el.bg(colors.selected)).rounded(4)
      .on_click((_, cx) => { if (!this.busy) action(cx); }).child(title);
    const permissions = rooms().find(room => room.id === this.room);
    const mayRedact = r.own ? permissions?.canRedactOwn : permissions?.canRedactOthers;
    const blocked = (replying || this.mode === "Edit") && !permissions?.canSendMessages
      || this.mode === "Remove" && !mayRedact;
    const actions = [];
    if (this.selection?.text) actions.push("Copy");
    if (this.canQuote && (isGuest() || permissions?.canSendMessages)) actions.push("Quote");
    if (r.eventId) {
      if (r.hasPreviewLinks && linkPreviews(this.room, r.eventId, false)?.hidden) actions.push("Unhide preview");
      if (r.message) {
        if (isGuest() || permissions?.canSendMessages) actions.push("Reply", "Reply in thread");
        if (isGuest() || permissions?.canReact) actions.push("React");
        if (!r.verificationRecipient) actions.push("Forward");
      }
      if (r.attachment || r.sticker && r.largeImage) actions.push("Download");
      if (r.externalUrl) actions.push("Source URL");
      if (r.location) actions.push("Open in OpenStreetMap");
      if (r.attachment?.audio || r.attachment?.video || r.location) actions.push("View profile");
       if (r.image || r.attachment?.video) {
        actions.push(mediaPreviewVisible(this.room, r.sender, r.eventId) ? "Hide preview" : "Show preview");
        if (mediaPreviewOverride(r.eventId) !== null) actions.push("Use room setting");
      }
      if (r.editable && permissions?.canSendMessages) actions.push("Edit");
       actions.push("Copy link", "Share", "View source");
       if (r.relatedEvent && presentation().developerMode) actions.push("View related event");
      if (!r.own) actions.push("Report");
      if (r.poll && !r.poll.ended && mayRedact) actions.push("End poll");
      if ((r.message || r.poll) && !isGuest() && permissions?.canPin) actions.push(permissions.pinnedEvents.includes(r.eventId) ? "Unpin" : "Pin");
      if ((r.message || r.poll) && mayRedact) actions.push("Remove");
    } else {
      if (r.status.startsWith("Failed:")) actions.push("Retry");
      if (r.status) actions.push("Cancel");
    }
    const close = cx => {
      if (this.mode === "Edit") setMessageEditDraft(this.room, r.eventId, null);
      this.target = null; cx.notify();
    };
    const panel = v_flex().bg(colors.panel).border_t(1).border_color(colors.border).p(8).gap(4)
      .when(["Reply", "Thread", "Edit"].includes(this.mode), el => el.key_context("ChatrixMessageEdit")
        .on_action("cancel-message-edit", (_, cx) => {
          if (this.busy) return;
          close(cx); focusComposer(this.room);
        }))
      .when(this.mode === "Edit" && !blocked && !this.busy, el => el
        .on_action("edit-previous", (_, cx) => editKey(this.editInput, this.room, null, r.eventId, "previous", cx))
        .on_action("edit-next", (_, cx) => {
          if (editKey(this.editInput, this.room, null, r.eventId, "next", cx) === "composer") focusComposer(this.room);
        }))
      .child(h_flex().items_center().gap(8).child(div().flex_1().child(messageSummary(r).slice(0, 80)))
          .child(button(this.mode === "Edit" ? "Cancel edit" : "Close", close)));
    if (this.mode === "Vote" && r.poll) {
      return panel.child(voteChoices(r.poll, this.choices, button, cx => {
          const room = this.room, choices = [...this.choices];
          this.busy = true; cx.notify();
          cx.spawn(async cx => {
            try { await voteInPoll(room, r.id, choices); if (this.target === r.id) this.target = null; }
            catch (error) { this.error = String(error); }
            this.busy = false; cx.notify();
          });
        }))
        .when(!!this.error, el => el.child(this.error));
    }
    if (this.mode === "Reported") return panel.child("Report sent to the homeserver")
      .when(!!this.error, el => el.child("Could not ignore this sender: " + this.error));
    return panel
      .when(this.mode === "React", el => el.child(this.reactionChoices.render(colors, r.ownReactions,
        permissions?.canRedactOwn)))
      .when(!this.mode, el => el.child(h_flex().flex_wrap().gap(5)
         .when(r.failedReactionCount > 0, bar => bar.child(button(`Resend ${r.failedReactionCount} reaction(s)`, cx => {
           const room = this.room;
           this.busy = true; cx.notify();
           cx.spawn(async cx => {
             try { await retryReactions(room, r.id); if (this.target === r.id) this.target = null; }
             catch (error) { this.error = String(error); }
             this.busy = false; cx.notify();
           });
         })))
         .children(actions.map(name => button(t(name), cx => {
           if (isGuest() && ["Quote", "Reply in thread", "Hide preview", "Show preview", "Unhide preview", "Use room setting"].includes(name)) {
             openSettings("register"); return;
           }
           if (name === "Reply in thread" && !hasRoomPanel()) return this.choose(r, "Thread", cx);
           if (name === "Copy" || name === "Quote") {
             if (name === "Copy") cx.write_to_clipboard(this.selection.text);
             else insertComposerText(this.room, quotedSelection(this.selection.text));
             this.target = null; cx.notify(); return;
           }
          if (name === "View profile") {
            this.target = null; cx.notify();
            cx.spawn(async () => { await openProfile(r.sender); });
            return;
          }
          if (name === "Source URL" || name === "Open in OpenStreetMap") {
            cx.open_url(name === "Source URL" ? r.externalUrl : mapUrl(r.location));
            close(cx); return;
          }
            if (!["Reply in thread", "Download", "Share", "View source", "View related event", "Hide preview", "Show preview", "Unhide preview", "Use room setting"].includes(name)) return this.choose(r, name, cx);
          const room = this.room;
          this.busy = true; this.error = ""; cx.notify();
          cx.spawn(async cx => {
            try {
                if (name === "Reply in thread") await openThread(room, r.threadRoot || r.eventId);
                else if (name === "Share") await openMessageShare(room, r.id);
                else if (name === "Unhide preview") await setLinkPreviewsHidden(room, r.eventId, false);
                else if (name === "View source") await openMessageSource(room, r.id);
                else if (name === "View related event") await openTimelineEvent(room, r.relatedEvent);
               else if (name === "Download") await downloadAttachment(room, r.eventId);
              else if (name === "Use room setting") await setMediaPreview(room, r.id);
              else await setMediaPreview(room, r.id, name === "Show preview");
              if (this.target === r.id) this.target = null;
            } catch (error) { this.error = String(error); }
            this.busy = false; cx.notify();
          });
        })))))
      .when(this.mode === "Report", el => el.child("Reason for reporting this message")
        .when(!!reportNotice(), d => d.child(TextView.html("report-notice", reportNotice()).scrollable(false).text_color(colors.text)))
        .child(button(this.ignoreSender ? "✓ Ignore sender" : "Ignore sender", cx => {
          this.ignoreSender = this.ignoreSender ? null : r.sender; cx.notify();
        })))
      .when(this.mode === "End poll", el => el.child("Ending this poll reveals the final results and closes voting."))
      .when(!!this.mode, el => el.child(h_flex().items_center().gap(5)
         .when(warn, d => d.child(encryptionWarning("unencrypted-reply", colors, t)))
         .when(!["Copy link", "Retry", "Cancel", "Pin", "Unpin", "End poll"].includes(this.mode), d => {
           if (this.mode === "Edit") {
             const edit = Textarea.new(this.editInput).disabled(blocked).h(64).px(6).bg(colors.field);
             return d.child(this.editMentions.editor(edit, colors, !blocked, null, cx).h(64));
           }
           const field = Input.new(this.input).disabled(blocked).flex_1().h(34).px(6).bg(colors.field);
           return d.child(replying ? this.replyMentions.editor(field, colors, !blocked, null, cx) : field);
         })
        .when(!blocked && !(this.mode === "Edit" && this.editMentions.recovery),
          d => d.child(button("Confirm " + this.mode, cx => this.submit(cx))))))
      .when(!!this.error || this.busy, el => el.child(div()
        .when(this.mode === "Remove" && !!this.error, d => d.role("status").accessibility_label(this.error).text_color(colors.critical))
        .child(this.error || "Working…")));
  }
  searchAll(cx, more) {
    const query = this.query.value().trim(), previous = this.globalResults;
    if (!query || previous?.loading || (more && !previous?.hasMore())) return;
    const page = more ? previous : new GlobalSearch(query, this.deviceSearch);
    page.loading = true;
    this.globalResults = page; this.searchError = ""; cx.notify();
    cx.spawn(async cx => {
      try {
        const error = await page.load(() => page === this.globalResults && roomSearchRequest() !== null,
          translator(presentation().language));
        if (page === this.globalResults) this.searchError = error || "";
      } catch (error) { if (page === this.globalResults) this.searchError = String(error); }
      finally { page.loading = false; cx.notify(); }
    });
  }
  searchResults(room, prefs, t, currentName) {
    const {colors, fontDelta, compact, timestamps, lowBandwidth} = prefs;
    const fadeContext = ["system", "dark", "light"].includes(prefs.theme);
    const placeholder = t("Find messages…");
    this.query.set_placeholder(placeholder);
    const query = this.query.value().trim();
    const global = this.allRooms, page = this.globalResults, local = global && deviceSearchEnabled();
    const names = global ? new Map(rooms().map(r => [r.id, r.name])) : null;
    const {items, atStart} = global ? {items:page?.visibleItems(names) ?? [], atStart:true} : searchRoomHistory(query);
    const complete = !this.searchError && (global ? page && !page.loading && !page.hasMore() : atStart && !this.loadingSearch);
    const rows = searchRows(items);
    const pattern = query && new RegExp(query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "giu");
    const first = rows.findIndex(r => r.match);
    const active = rows.findIndex(r => r.id === this.focusedResult);
    const cursor = active < 0 ? first : active;
    const move = (index, cx) => {
      if (!rows[index]) return;
      this.focusedResult = rows[index].id;
      this.searchFocus.focus();
      cx.notify();
    };
    const button = (id, text, action) => Button.new(id).accessibility_label(t(text)).p(6).rounded(5).cursor_pointer()
      .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
      .on_click((_, cx) => action(cx)).child(div().when(id === "scope", el => el.underline()).child(t(text)));
    const status = text => div().role("status").accessibility_label(text).text_color(colors.muted).child(text);
    const count = !!query && (!global || (page && !page.loading && (!this.searchError || items.length)));
    const scope = button("scope", global ? "Search this room" : "Search all rooms", cx => {
      this.allRooms = !global;
      this.hoveredResult = this.focusedResult = this.globalResults = null;
      this.searchError = ""; this.query.focus(); cx.notify();
    }).text_size(15 + fontDelta).font_medium();
    return v_flex().size_full().px(12).pb(18).gap(6).bg(colors.background).text_color(colors.text).text_size(14 + fontDelta)
      .id("message-search").on_size_change(({width}, cx) => {
        const wide = width >= 520;
        if (wide !== this.wideSearch) { this.wideSearch = wide; cx.notify(); }
      })
      .on_action("focus-chat", () => this.query.focus())
      .child(h_flex().flex_none().min_h(84).py(12).items_center().gap(8)
        .child(div().flex_none().p(8).rounded(8).bg(colors.eventCard)
          .child(svg("shipped/icons/search.svg").w(24).h(24).text_color(colors.muted)))
        .child(v_flex().flex_1().min_w(0).text_size(15 + fontDelta).key_context("ChatrixSearchQuery")
          .on_action("query-down", (_, cx) => move(first, cx))
          .on_action("query-up", (_, cx) => move(rows.findLastIndex(r => r.match), cx))
          .child(Input.new(this.query).accessibility_label(placeholder).w_full().h(36 + fontDelta).px(6).rounded(6).bg(colors.field))
          .when(count, el => el.child(status(items.length
            ? t(items.length === 1 ? "1 match" : "{count} matches", {count:items.length})
            : t(atStart ? "No matching messages" : "No matches in loaded messages")).px(6).text_size(13 + fontDelta))))
        .when(this.wideSearch, el => el.child(scope.mr(10)))
        .child(Button.new("close-search").accessibility_label(t("Close")).tooltip(t("Close")).cursor_pointer()
          .w(32).h(32).flex_none().items_center().justify_center().rounded(16).text_color(colors.criticalText)
          .hover(el => el.bg(colors.field)).focus(el => el.border(1).border_color(colors.accent))
          .on_click(() => showRoomSearch(false)).child(svg("shipped/icons/close.svg").w(20).h(20))))
      .when(!this.wideSearch || local || global && !!query, el => el.child(h_flex().items_center().flex_wrap().gap(6)
        .when(!this.wideSearch, row => row.child(scope))
        .when(local, el => el.child(button("search-source", this.deviceSearch ? "Use homeserver" : "On this device", cx => {
          this.deviceSearch = !this.deviceSearch; this.hoveredResult = this.focusedResult = this.globalResults = null;
          this.searchError = ""; this.query.focus(); cx.notify();
        })))
        .when(global && !!query, el => el.child(button("run-search", "Find", cx => this.searchAll(cx, false))))))
      .when(global, el => el.child(status(t(!local
        ? "Find sends the query to your homeserver. Local indexing is off."
        : this.deviceSearch
        ? "Search messages indexed on this device, including decrypted messages."
        : "Find sends the query to your homeserver and also searches messages on this device."))))
      .when(global && page?.loading, el => el.child(status(t("Searching…"))))
      .when(global && page?.hasMore() && !page.loading, el => el.child(button("more-global", "More results", cx => this.searchAll(cx, true))))
      .when(!!query && !atStart, el => el.child(button("search-earlier", this.loadingSearch ? "Searching…" : "Search earlier messages", cx => {
        if (this.loadingSearch) return;
        this.loadingSearch = true; this.searchError = ""; cx.notify();
        cx.spawn(async cx => {
          try { await loadEarlierHistory(room); }
          catch (error) { if (selectedRoom() === room) this.searchError = String(error); }
          finally { this.loadingSearch = false; cx.notify(); }
        });
      })))
      .child(div().flex_1().min_h(0).key_context("ChatrixSearchResults")
        .on_action("result-up", (_, cx) => cursor === 0 ? this.query.focus() : move(cursor - 1, cx))
        .on_action("result-down", (_, cx) => move(cursor + 1, cx))
        .on_action("result-home", (_, cx) => move(0, cx))
        .on_action("result-end", (_, cx) => move(rows.length - 1, cx))
        .child(list("search-results-" + (global ? "all" : room), rows.length, i => rows[i].id, i => {
          const r = rows[i];
          const previous = r.start ? null : rows[i - 1];
          const time = r.timestamp != null && formatTimestamp(r.timestamp);
          const newDay = time && (previous?.timestamp == null || formatTimestamp(previous.timestamp)?.date !== time.date);
          const grouped = !newDay && prefs.layout !== "irc" && continuesMessage(r, previous);
          const sender = contactLabel(r.sender) || r.name || r.sender;
          const roomName = global ? names.get(r.room) || r.room : "";
          const notice = r.stateEventType && (r.membership
            ? stateNoticeContent(r, sender, global && r.room !== room ? null : currentName, t, colors, this.revealedBans)
            : sender + " · " + t(r.body));
          const label = notice ? global ? "Show context in {room}: {body}" : "Show context: {body}" : global
            ? r.match ? "Show message from {sender} in {room}: {body}" : "Show context from {sender} in {room}: {body}"
            : r.match ? "Show message from {sender}: {body}" : "Show context from {sender}: {body}";
          const size = compact ? 22 : 30;
          const activeRow = this.hoveredResult === r.id || this.searchFocus.is_focused() && i === cursor;
          const clock = time && (timestamps || prefs.layout === "irc" || activeRow);
          const row = Button.new(r.id).item_action(r.id).w_full().justify_start().cursor_pointer()
            .tab_stop(i === cursor).when(i === cursor, el => el.track_focus(this.searchFocus))
            .accessibility_label(t(label, {sender, room:roomName, body:notice || r.body}))
            .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
            .child(v_flex().flex_1().min_w(0).relative().pl(compact ? 54 : 110).pr(this.wideSearch && !compact ? 90 : 12)
              .when(!r.match && fadeContext && !activeRow, el => el.opacity(0.4))
              .pt(grouped || notice ? 0 : compact ? 6 : 14)
              .when(!grouped && !notice, el => el.child(h_flex().items_center().ml(compact ? -36 : -56).gap(compact ? 14 : 26)
                .child(avatar(lowBandwidth ? null : r.avatar, sender, r.sender, size))
                .child(div().min_w(0).truncate().text_size(15 + fontDelta).font_semibold()
                  .text_color(avatarFallback(r.sender, sender).foreground).child(sender))))
              .child(div().relative()
                .child(notice ? h_flex().items_center().gap(6).min_h(20).text_size(13 + fontDelta).text_color(colors.muted)
                  .child(avatar(lowBandwidth ? null : r.avatar, sender, r.sender, 14))
                  .child(div().min_w(0).child(notice))
                  : div().min_w(0).py(2).text_size(15 + fontDelta).line_height(`${22 + fontDelta}px`)
                  .when(r.highlighted, line => line.bg(colors.messageHighlight).rounded(8)
                    .when(!compact, el => el.ml(-64).pl(64)))
                  .text_color(r.match || fadeContext ? colors.text : colors.muted).child(searchBody(r, pattern, colors, 15 + fontDelta)))
                .when(clock, line => line.child(div().absolute().left(compact ? -54 : -70).top(notice ? 2 : 4)
                  .text_size(10 + fontDelta).text_color(colors.muted).child(time.clock)))));
          return v_flex()
            .when(i === 0 && complete, el => el.child(div().px(6).pb(18).font_bold().text_size(23 + fontDelta)
              .child(t("No more results"))))
            .when(global && rows[i - 1]?.room !== r.room, el => el.child(div().px(6).pb(12).font_bold()
              .text_size(18 + fontDelta).child(t("Room: {room}", {room:roomName}))))
            .when(newDay, el => el.child(dateDivider("search-day-" + r.id, time.dayLabel, colors, fontDelta).px(compact ? 8 : 46)))
            .child(row);
        }, {alignBottom:true, scrollTo:cursor >= 0 && this.searchFocus.is_focused() ? cursor : null}).size_full()
        .on_item_hover((id, hovered, cx) => {
          if (!hovered && id !== this.hoveredResult) return;
          this.hoveredResult = hovered ? id : null;
          cx.notify();
        }).on_item_click((id, cx) => {
          if (global) {
            const hit = rows.find(item => item.id === id);
            if (hit) cx.spawn(async cx => {
              try { await openTimelineEvent(hit.room, hit.id); }
              catch (error) { this.searchError = String(error); cx.notify(); }
            });
            return;
          }
          this.reveal = id; this.highlight = id; this.target = null; showRoomSearch(false);
        })))
      .when(!!this.searchError, el => el.child(this.searchError));
  }
  senderDivider(room, left, width, maxWidth, colors) {
    const clamp = value => Math.round(Math.max(20, Math.min(maxWidth, value)));
    const save = (cx, drag, reset) => {
      drag.saving = true;
      cx.spawn(async cx => {
        try {
          if (reset) await setIrcDisplayNameWidth(room);
          else await setIrcDisplayNameWidth(room, drag.width);
        } catch (e) { this.widthError = String(e); }
        finally {
          if (this.senderDrag === drag) this.senderDrag = null;
          cx.notify();
        }
      });
    };
    return div().id("sender-divider").absolute().top(0).bottom(0).left(left).w(ircGap)
      .cursor_col_resize().hover(el => el.bg(colors.border))
      .tooltip("Drag to resize sender names. Double-click to reset.")
      .on_mouse_down("left", (event, cx) => {
        this.widthError = "";
        const drag = {x:event.position.x, initial:width, width};
        this.senderDrag = drag;
        if (event.click_count === 2) save(cx, drag, true);
        cx.stop_propagation();
      })
      .on_window_mouse_move((event, cx) => {
        const drag = this.senderDrag;
        if (!drag || drag.saving) return;
        if (event.pressed_button !== "left") { this.senderDrag = null; cx.notify(); return; }
        drag.width = clamp(drag.initial + event.position.x - drag.x);
        cx.notify();
      })
      .on_window_mouse_up("left", (event, cx) => {
        const drag = this.senderDrag;
        if (!drag || drag.saving) return;
        drag.width = clamp(drag.initial + event.position.x - drag.x);
        if (drag.width === drag.initial) { this.senderDrag = null; cx.notify(); }
        else save(cx, drag, false);
      });
  }
  render(cx) {
    const room = selectedRoom(), count = timelineLength(), first = timelineItem(0)?.id;
    const navigation = timelineNavigation();
    const prefs = presentation();
    const t = translator(prefs.language);
    const { colors, compact, fontDelta, ircDisplayNameWidth, imageSize, timestamps, twelveHour, showReadReceipts, bigEmoji } = prefs;
    const chatCard = roomPanel() === "timeline";
    const layout = chatCard && prefs.layout === "irc" ? "group" : prefs.layout;
    const linked = roomListPage().linkedRoom;
    if (linked) {
      this.readers.close();
      this.reactionPicker.close();
      this.hoveredRow = this.focusedRow = null;
      if (this.preview?.room !== linked.room || this.preview.event !== linked.event) {
        const preview = this.preview = new RoomPreview(linked.room, linked.event);
        cx.timer.after(0, cx => { if (this.preview === preview) preview.load(cx, preview.event ? "linked" : "latest"); });
      }
      return this.preview.render(prefs);
    }
    this.preview = null;
    if (room !== this.room || layout !== "irc") { this.senderDrag = null; this.widthError = ""; }
    const clockWidth = Math.ceil((12 + fontDelta) * (twelveHour ? 5 : 3.8));
    const nameLeft = rowPadding + clockWidth + ircAvatar + 2 * ircGap;
    const maxNameWidth = Math.max(20, Math.min(600, (this.listWidth ?? 900) - nameLeft - 84));
    const nameWidth = Math.min(maxNameWidth, this.senderDrag?.width ?? ircDisplayNameWidth);
    if (!room) {
      this.room = null;
      this.home ??= new Home();
      return this.home.render(colors, fontDelta, t).track_focus(this.homeFocus)
        .role("main").accessibility_label("Welcome home")
        .focus(el => el.border(2).border_color(colors.accent))
        .on_action("focus-chat", () => this.homeFocus.focus());
    }
    this.home = null;
    let roomMembers;
    const member = id => (roomMembers ??= new Map(members().map(m => [m.id, m]))).get(id);
    const currentName = id => prefs.useOnlyCurrentProfiles && member(id)?.name;
    if (room !== this.room) {
      this.pinCount = 0;
      this.receivedAtEnd = navigation.received;
      this.spoilers = new Spoilers();
      this.expandedReactions = new Set();
      this.linkPreviews = new LinkPreviews();
      this.firstIndex = 0; this.target = null; this.highlight = null; this.reveal = null;
      this.showCreation = false;
      this.invite = null;
      this.query.set_value(""); this.searchError = ""; this.navError = "";
    }
    const newTimeline = navigation.generation !== this.generation;
    if (newTimeline) {
      this.firstIndex = 0; this.highlight = null; this.target = null; this.generation = navigation.generation;
      this.viewport = null;
    }
    if (newTimeline || room !== this.room) {
      this.reactionPicker.close();
      this.revealedBans = new Set();
      this.readers.close();
      this.hoveredRow = this.focusedRow = null;
    }
    this.room = room;
    const request = roomSearchRequest();
    if (request !== null && request !== this.lastSearchRequest) {
      const initial = roomSearchInitialQuery();
      if (initial !== null) this.query.set_value(initial);
      this.hoveredResult = this.focusedResult = null;
      this.query.focus();
      if (initial !== null || this.lastSearchRequest == null) {
        this.allRooms = false; this.deviceSearch = false; this.globalResults = null; this.searchError = "";
      }
    }
    this.lastSearchRequest = request;
    if (request !== null) {
      this.readers.close();
      this.reactionPicker.close();
      this.hoveredRow = this.focusedRow = null;
      return this.searchResults(room, prefs, t, currentName);
    }
    if (!navigation.historical && this.viewport?.atEnd) this.receivedAtEnd = navigation.received;
    const navigated = navigation.revision !== this.navRevision;
    const revealEnd = this.navRevision != null && navigated && !navigation.target;
    if (navigated) {
      this.navRevision = navigation.revision;
      this.reveal = this.highlight = navigation.target;
    }
    const reveal = this.reveal ? timelineIndex(this.reveal) : null;
    const group = creationGroup(count, this.showCreation, reveal, t);
    if (group?.open) this.showCreation = true;
    const position = i => group ? group.position(i) : i;
    const itemAt = i => group ? group.at(i) : i;
    const length = count + (group?.offset || 0);
    if (!newTimeline && first !== this.first && this.anchor) {
      const i = position(timelineIndex(this.anchor));
      if (i !== null) this.firstIndex -= i - this.anchorIndex;
    }
    this.first = first;
    this.anchorIndex = Math.floor(length / 2);
    const anchor = itemAt(this.anchorIndex);
    this.anchor = typeof anchor === "number" ? timelineItem(anchor)?.id : null;
    const scrollTo = this.timelineEdge === "first" ? 0 : this.timelineEdge === "last" || revealEnd ? length : position(reveal);
    this.timelineEdge = null;
    this.reveal = null;
    const id = "messages-" + room + "-" + navigation.generation;
    const latest = (cx, focusDraft) => {
      if (navigation.historical) {
        cx.spawn(async cx => {
          try {
            await returnToLive(room);
            if (focusDraft && selectedRoom() === room) focusComposer(room);
          } catch (error) { this.navError = String(error); }
          cx.notify();
        });
      } else {
        this.timelineEdge = "last";
        if (focusDraft) focusComposer(room);
        cx.notify();
      }
    };
    const status = connection();
    const reading = status === "online" && !navigation.historical && !prefs.lowBandwidth;
    const readPosition = (key, cx, send) => {
      if (room !== selectedRoom() || timelineNavigation().generation !== navigation.generation) return;
      const index = group && (key === "intro-encryption" || key === "intro-invites" || group.actions.has(key)) ? group.start :
        group && key === group.summary ? group.end - 1 : timelineIndex(key);
      if (index === null) return;
      for (let i = index; i >= 0; i--) {
        const item = timelineItem(i);
        if (item?.eventId && !item.threadRoot) {
          cx.spawn(async () => { await send(room, item.eventId); });
          break;
        }
      }
    };
    const dwell = reading ? {watchKey:readMarkerRow(), visibleMs:prefs.readMarkerInViewThresholdMs,
      offscreenMs:prefs.readMarkerOutOfViewThresholdMs, idleMs:120000,
      onElapsed:(key, cx) => readPosition(key, cx, advanceReadMarker)} : undefined;
    const marker = readMarkerPosition();
    const markerAbove = this.viewport && (marker === "before" ||
      typeof marker === "number" && position(marker) < this.viewport.first);
    const markerAction = (cx, action, focusDraft) => cx.spawn(async cx => {
      this.navError = "";
      try {
        await action();
        if (focusDraft && selectedRoom() === room) focusComposer(room);
      } catch (error) { this.navError = String(error); }
      cx.notify();
    });
    const info = group?.room;
    let actionRoom = info;
    const permissions = () => actionRoom ??= rooms().find(item => item.id === room);
    if (this.invite) {
      this.hoveredRow = this.focusedRow = null;
      const target = rooms().find(r => r.id === this.invite.roomId);
      if (target) return v_flex().size_full().p(16).bg(colors.panel).text_color(colors.text)
        .child(this.invite.render(target, colors, cx => { this.invite = null; cx.notify(); }));
      this.invite = null;
    }
    // Keep room for timestamps and receipts, but give it back when People is open.
    const narrow = chatCard || this.listWidth < 520;
    const tight = narrow || compact;
    const compactRoom = compact && layout === "group" && !narrow;
    const receiptFor = messageReceipts(count, timelineItem, member, prefs, t, this.readers);
    let unreadThreads;
    const scale = compactRoom ? (16 + fontDelta) / 16 : (15 + fontDelta) / 15;
    const messageHeight = Math.round(22 * scale);
    const noticeHeight = Math.max(14, Math.round(16 * (13 + fontDelta) / 13));
    // At small text sizes the 30 px picture still needs the full sender row.
    const senderGap = compactRoom ? Math.round(6 * scale) : 6;
    const senderHeight = Math.max(26, Math.round(20 * scale) + senderGap);
    const toolRow = this.target && this.mode === "Options" ? this.target : this.toolFocus.target(this.hoveredRow, this.focusedRow);
    const row = position => {
      const index = itemAt(position);
      const action = group?.actions.get(index);
      const inset = chatCard ? 44 : compact ? 24 : 82;
      const trailing = chatCard ? 45 : compact ? 16 : 42;
      if (index === "intro-encryption") {
        return v_flex().id(index).w_full().items_center().pl(tight ? 24 : 128).pr(tight ? 16 : 80).pt(compact ? 8 : 40)
          .child(encryptionNotice(null, info, colors, fontDelta, t));
      }
      if (index === "intro-invites") {
        return h_flex().id(index).pl(inset).pr(trailing).pt(compact ? 8 : 28).gap(12).flex_wrap()
          .children(group.invites.map(([key, invite], i) => Button.new(key).item_action(key)
            .accessibility_label(invite.label).cursor_pointer().rounded(20).px(16).min_h(40).max_w_full()
            .bg(i === 0 ? colors.text : colors.background).text_color(i === 0 ? colors.background : colors.text)
            .border(1).border_color(i === 0 ? colors.text : colors.border)
            .focus(el => el.border_color(colors.accent)).font_semibold().text_size(14 + fontDelta).gap(5)
            .child(svg("shipped/icons/invite-person.svg").flex_none().w(20).h(20))
            .child(div().min_w(0).child(invite.label))));
      }
      if (action) return h_flex().id(index).pl(inset).pr(trailing).gap_x(4).flex_wrap()
        .text_size(15 + fontDelta).items_center()
        .child(Button.new(index).item_action(index).accessibility_label(action.label).min_h(24).cursor_pointer()
          .focus(el => el.bg(colors.selected)).font_semibold().underline().child(action.label))
        .when(!info.topic, el => el.children(t("to help people know what it is about.").split(" ")
          .map(word => div().max_w_full().text_color(colors.muted).child(word))));
      if (group && index === group.summary) {
        const creator = group.creator, name = contactLabel(creator.sender) || creator.name || creator.sender;
        const toggle = t(group.open ? "Collapse" : "Expand");
        return h_flex().id(group.summary).pl(inset).pr(trailing).pt(compact ? 12 : 48).pb(8).items_start().gap(4).cursor_pointer()
          .when(group.open, el => el.child(div().flex_1().h(messageHeight).border_b(1).border_color(colors.border)))
          .when(!group.open, el => el.child(avatar(creator.avatar, name, creator.sender, 14))
            .child(div().flex_1().min_w(0).text_size(13 + fontDelta).line_height(`${messageHeight}px`).text_color(colors.muted)
              .child(t(info?.direct ? "{name} created this DM." : "{name} created and configured the room.", {name}))))
          .child(Button.new("toggle-creation").item_action(group.summary).accessibility_label(toggle)
            .flex_none().cursor_pointer().font_semibold().underline().text_size(15 + fontDelta).line_height(`${messageHeight}px`).text_color(colors.text)
            .focus(el => el.bg(colors.selected)).child(toggle.toLowerCase()));
      }
      const r = timelineItem(index);
      if (!r) return div();
      if (group && index === group.start && info) {
        const name = contactLabel(r.sender) || r.name || r.sender;
        const detail = introDetail(info, r, name, t);
        const heading = 24 + fontDelta;
        const lineHeight = `${Math.round((15 + fontDelta) * 1.5)}px`;
        let face = avatar(info.avatar, info.name, info.dmPartner || info.id, 52);
        if (info.dmPartner || (!info.direct && info.avatar)) {
          const label = info.dmPartner
            ? t("View profile: {name}", {name:contactLabel(info.dmPartner) || member(info.dmPartner)?.name || info.dmPartner})
            : t("View room picture: {name}", {name:info.name});
          face = Button.new("intro-picture").item_action(info.dmPartner ? r.id : "view-room-picture").accessibility_label(label).tooltip(label)
            .w(52).h(52).rounded(26).cursor_pointer().focus(el => el.border(2).border_color(colors.accent)).child(face);
        } else if (!info.direct && info.access.canEditAvatar && !isGuest()) {
          face = addPhotoButton("intro-avatar", t("Add a photo, so people can easily spot your room."), face, colors)
            .item_action("intro-avatar");
        }
        const afterWarning = group.at(position - 1) === "intro-encryption";
        return v_flex().id(r.id).pl(inset).pr(trailing).pt(afterWarning ? 10 : compact ? 12 : 40)
          .child(face)
          .child(div().pt(compact ? 8 : 24).pb(compact ? 6 : 16).font_semibold().text_size(heading)
            .line_height(`${Math.round(heading * 1.25)}px`).child(info.name))
          .child(TextView.html("intro-detail-" + info.id, detail).scrollable(false).selectable(false)
            .text_size(15 + fontDelta).line_height(lineHeight).text_color(colors.muted))
          .when(info.direct && info.activeMemberCount === 2, el => el.child(div().text_size(15 + fontDelta).line_height(lineHeight).text_color(colors.muted)
            .child(t("Only the two of you are in this conversation, unless either of you invites anyone to join."))))
          .when(!info.direct && !!info.topic, el => el.child(info.formattedTopic ?
            TextView.html("intro-topic-" + info.id, info.formattedTopic).scrollable(false).text_size(16 + fontDelta).text_color(colors.text) :
            div().child(info.topic)));
      }
      if (r.divider) return divider(r, prefs, t);
      if (!r.sender) return div().id(r.id).px(16).py(5).text_size(12 + fontDelta).text_color(colors.muted).child(r.body);
      const name = contactLabel(r.sender) || r.name || r.sender;
      if (r.hiddenByPolicy) return v_flex().id(r.id).px(16).py(5).cursor_pointer()
        .child(div().text_color(colors.muted).child(name + " · " + r.body))
        .child(div().text_color(colors.accent).child("Reveal message"));
      if (r.pollEnd) return v_flex().id(r.id).pl(inset).pr(32).py(12)
        .when(r.id === this.highlight, el => el.bg(colors.selected))
        .child(h_flex().items_center().gap(8).text_color(colors.muted)
          .child(div().role("status").accessibility_label(t("Poll ended") + ": " + r.body).child(t("Poll ended")))
          .child(senderName(r, name, fontDelta)).child(eventClock(r, 12 + fontDelta, colors, t)))
        .child(pollCard({...r, poll:r.pollEnd}, false, prefs, t));
      // Reading a message must not split a sender group. A date still does.
      let previous = index > 0 ? timelineItem(index - 1) : null;
      if (previous?.divider === "read" && index > 1) previous = timelineItem(index - 2);
      const grouped = layout === "group" && continuesMessage(r, previous);
      const large = imageSize === "large", media = large ? r.largeImage : r.image;
       const visibleMedia = (media || r.attachment?.video) && mediaPreviewVisible(room, r.sender, r.eventId || "");
       const preview = visibleMedia && timelinePicture(room, r, large, prefs);
      const bubble = layout === "bubble" && r.message;
      const stateNotice = r.stateEventType && layout !== "irc";
      const encryption = !!r.encryptionChange && layout !== "irc";
      const highlighted = r.highlighted && r.id !== this.highlight;
      const gutter = layout === "group" && !narrow && !(stateNotice && compact);
      const wideGroup = gutter && !stateNotice;
      const compactText = compactRoom && r.message && !r.attachment && !r.sticker;
      const selectedLine = compactText && r.id === this.highlight;
      const cardGroup = chatCard && layout === "group" && !encryption;
      const cardMessage = cardGroup && !stateNotice;
      const clockSize = chatCard ? 12 + fontDelta : Math.max(9, Math.round(10 * (16 + fontDelta) / 16));
      const clockSpace = cardGroup ? Math.max(46, Math.ceil(clockSize * (twelveHour ? 5.5 : 3.5)))
        : encryption ? 46 : wideGroup || stateNotice && !compact ? 64 : compact ? 44 : 56;
      const sideClock = cardGroup || layout === "group" && !(stateNotice && compact) && !(encryption && tight)
        && clockSize * (twelveHour ? 4.4 : 3) <= clockSpace;
      const hovered = this.hoveredRow === r.id || this.hoveredRow === "tools:" + r.id;
      const showTime = timestamps || layout === "irc" || index === count - 1
        || hovered || this.focusedRow === r.id || this.target === r.id;
      const groupPadding = grouped || cardMessage ? 0 : compact ? Math.round(4 * scale) : 18;
      const bodyTop = grouped || stateNotice ? 0 : senderHeight + groupPadding;
      const tools = toolRow === r.id
        && (r.message || r.poll) && (r.eventId || r.status) && (!this.target || this.mode === "Options")
        && !r.hiddenByPolicy && !this.reactionPicker.target && !isGuest() && permissions();
      const clock = showTime && eventClock(r, sideClock ? clockSize : 12 + fontDelta, colors, t);
      const inlineClock = clock && !sideClock && layout !== "irc";
      const withTools = line => {
        const bar = messageTools(r, tools, false, prefs, t, this.toolFocus);
        if (!bar) return line;
        if (layout === "group") {
          // Sender and inline clock buttons are one em tall unless the sender row has a minimum.
          const padded = wideGroup || cardMessage;
          const padding = padded ? 0 : compact || grouped ? 1 : 5;
          const heading = grouped ? (inlineClock || r.status ? 12 + fontDelta : 0)
            : padded ? bodyTop : 15 + fontDelta;
          bar.top(padding + heading - 48);
          if (!chatCard && this.listWidth >= 520) bar.right(showReadReceipts ? 112 : 32);
        }
        return line.relative().child(bar);
      };
      const withClock = line => cardGroup ? line.relative().child(h_flex().absolute().right(12).top(bodyTop + 2)
        .w(clockSpace).h(stateNotice ? noticeHeight : messageHeight).items_center().justify_center().child(clock)) : line.relative().child(div().absolute()
        .left(encryption ? 18 : clockSpace === 64 ? 9 : 0).w(clockSpace).flex().justify_center()
        .top(encryption ? 26 : wideGroup ? bodyTop + (compact ? 0 : 1) : grouped || stateNotice ? 2 : compact ? 23 : 35)
        .when(wideGroup, box => box.h(messageHeight).items_center()).child(clock));
      const receipt = receiptFor(r);
      // Centre the receipt's 14 px picture on the last line of a membership notice.
      // In compact groups keep the 24 px button's centre 2 px inside the last line.
      const receiptBottom = encryption ? 0 : stateNotice && !compact ? (noticeHeight - 18) / 2
        : wideGroup && compact ? messageHeight - 14 : 1;
      // The sent check fits in the text margin. Keep it above reactions and thread previews.
      const inlineStatus = compactText && !showReadReceipts && !!receipt;
      const withReceipt = line => line.relative().child(div().absolute().right(cardGroup ? 12 : 42)
        .bottom(cardGroup ? 0 : receiptBottom).child(receipt));
      // Compound's tighter letter spacing shortens Noto Sans lines by about 2%.
      const big = r.emojiOnly && bigEmoji;
      const compactPlain = compactText && !big && !r.formattedBody && prefs.font === "Noto Sans";
      const bodySize = big ? 48 : compactPlain ? 14.7 * scale : 15 + fontDelta;
      const footer = messageFooter(r, permissions(), prefs, t, member, this.expandedReactions, this.reactionPicker.target === r.id);
      const body = v_flex().min_w(0).max_w_full()
           .when(grouped && !isGuest(), el => this.toolFocus.continuation(el.id("continuation"), r,
             timestamps || index === count - 1, t))
           .when(encryption, el => el.flex_1().items_center())
           .when(layout === "irc", el => el.flex_1().when(!!r.status, box => box.child(div().text_size(12 + fontDelta).text_color(colors.muted).child(r.status))))
          .when(!bubble && (compactText || highlighted || layout === "group" && tools || !!r.poll), el => el.flex_1())
          .when(bubble, el => el.bg(highlighted ? colors.messageHighlight : r.own ? colors.selected : colors.field).px(10).py(6).rounded(12))
          .when(!stateNotice && (!grouped || inlineClock || !!r.status) && layout !== "irc", el => el.child(h_flex().items_center().gap(6)
            .when((wideGroup || cardMessage) && !grouped, line => line.min_h(senderHeight).pb(senderGap))
            .when(!grouped, line => line.child(senderName(r, name, fontDelta)))
            .when(inlineClock, line => line.child(clock))
            .when(!!r.status, line => line.child(div().text_size(12 + fontDelta).text_color(colors.muted).child(r.status)))))
              .when(!!preview, el => el.child(preview))
            .when((media || r.attachment?.video) && !visibleMedia, el => el.child(div().text_color(colors.muted).child("Media preview hidden")))
          .when(!!r.replyTo || !!r.threadRoot, el => el.child(div().text_size(12 + fontDelta)
            .text_color(colors.muted).child(r.threadRoot ? "Thread reply" : "Reply")))
            .when(encryption, el => el.child(encryptionNotice(r, rooms().find(item => item.id === room), colors, fontDelta, t))
              .when(inlineClock, box => box.child(clock)))
            .when(!encryption && !r.poll && (!r.sticker || !preview), el => el.child(h_flex().gap(4).items_start()
              .when(r.edited, line => line.items_end())
             .when(!bubble && highlighted, line => line.bg(colors.messageHighlight).rounded(4))
              .when(wideGroup && !compact, line => line.pt(1).pb(3))
              .when(cardMessage, line => line.py(2))
              // GPUI counts the trailing space when wrapping. Allow it in the 34 px end margin.
              .when(compactText, line => line.pr(compactPlain ? 34 - Math.round(bodySize * 0.26) : 34))
              .when(wideGroup && (highlighted || tools || selectedLine), line => line.ml(-64).pl(64).rounded(8))
              .when(selectedLine, line => line.bg(colors.eventCard).border_l(4).border_color(colors.text).pl(60))
              .when(layout === "group" && !!tools && !highlighted && r.id !== this.highlight,
                line => line.rounded(8).bg(colors.eventCard))
              .when(r.emote, el => el.child("* " + name))
              .when(stateNotice && inlineClock, el => el.child(clock))
               .child(stateNotice || r.pinChange || r.widgetChange || r.membership?.kind === "ban" ? div().min_w(0).text_size(13 + fontDelta).text_color(colors.muted)
                  .when(stateNotice && !compact, text => text.line_height(`${noticeHeight}px`))
                 .child(stateNoticeContent(r, name, currentName, t, colors, this.revealedBans))
                  : r.verificationRecipient ? verificationCard(r, name, prefs, t)
                  : r.formattedBody ? this.spoilers.render("formatted-" + r.id, r.formattedBody, bodySize, prefs)
                 : r.message ? plainMessage("body-" + r.id, r.body, index, colors).text_size(bodySize)
                    .when((wideGroup || cardMessage) && bodySize !== 48, text => text.line_height(`${messageHeight}px`))
                  : div().min_w(0).text_size(bodySize).child(r.stateEventType === "m.room.tombstone" ? t("Upgraded this room.") : r.body))
              .when(r.edited, line => line.child(editedMarker(r, prefs, t)))
              .when(inlineStatus, line => line.relative().child(div().absolute().right(5)
                .bottom((messageHeight - 24) / 2).child(receipt)))))
            .when(r.hasPreviewLinks && !!r.eventId, el => el.child(this.linkPreviews.render(room, r, null, colors)))
             .when(r.attachment?.audio && !!r.eventId, el => el.child(audioControl(r, room, colors)))
             .when(r.attachment?.video && !!r.eventId, el => el.child(this.video.render(r, colors)))
            .when(!!r.location, el => el.child(mapLink(r, colors)))
            .when(!!r.poll, el => el.child(pollCard(r, isGuest() || permissions()?.canVote, prefs, t)))
           .when(!!footer, el => el.child(footer))
          .when(!!r.eventId && !!r.threadSummary && hasRoomPanel(), el => {
            unreadThreads ??= permissions()?.muted ? {} : threadActivity().find(a => a.room === room)?.roots ?? {};
            return el.child(threadSummary(r, member, unreadThreads[r.eventId], this.listWidth < 520, prefs, t));
          })
          .when(!cardGroup && !gutter && !!receipt, el => el.child(h_flex().child(receipt)));
      const size = stateNotice ? 14 : compact && !wideGroup ? 22 : 30;
      if (cardGroup) {
        // Keep the right gutter even when the timestamp only appears on hover.
        // The receipt sits below the clock, inside the row's clickable bounds.
        return h_flex().id(r.id).relative().pl(inset).pr(12 + clockSpace)
          .pt(stateNotice ? 3 : 0).pb((stateNotice ? 4 : 1) + (receipt ? 20 : 0))
          .when(r.id === this.highlight, el => el.bg(colors.selected))
          .child(body)
          .when(!!clock, withClock)
          .when(!!receipt, withReceipt)
          .when(!grouped, el => el.child(div().absolute().left(stateNotice ? 26 : 20 - size / 2)
            .top(stateNotice ? 3 : 14).child(senderAvatar(r, name, size, colors, t))))
          .when(!!tools, withTools);
      }
      if (wideGroup) {
        // The name and all continuations line up with the room introduction.
        // Paint the avatar after the highlight, which extends into its gutter.
        return h_flex().id(r.id).relative().pl(82).pr(showReadReceipts ? 112 : receipt && !compactText ? 72 : 32)
          .min_h(bodyTop + messageHeight + (compact ? 0 : 4))
          .pt(groupPadding).when(r.id === this.highlight && !selectedLine, el => el.bg(colors.selected))
          .child(body)
          .when(sideClock && !!clock, withClock)
          .when(!!receipt && !inlineStatus, withReceipt)
          .when(!grouped, el => el.child(div().absolute().left(26).top(compact ? 2 : 14)
            .child(senderAvatar(r, name, size, colors, t))))
          .when(!!tools, withTools);
      }
      return h_flex().id(r.id).items_start().gap(layout === "irc" ? ircGap : stateNotice || compact ? 6 : 10).px(rowPadding).py(stateNotice || compact || grouped || layout === "irc" ? 1 : 5)
        .when(r.id === this.highlight, el => el.bg(colors.selected))
        .when(bubble && r.own, el => el.justify_end())
         .when(layout === "irc", el => el
           .child(h_flex().w(clockWidth).flex_none().justify_end().when(!!clock, box => box.child(clock)))
           .child(senderAvatar(r, name, ircAvatar, colors, t))
           .child(senderName(r, name, fontDelta).w(nameWidth).flex_none().justify_end().text_size(13 + fontDelta)))
           .when(stateNotice && !encryption, el => el.pl(chatCard ? 26 : inset).when(!compact, line => line.pt(3).pb(2)))
          .when(encryption, el => el.pl(tight ? 24 : 64).pr(tight ? 16 : 156))
          .when(encryption, el => el.py(compact ? 4 : 10))
        .when(layout !== "irc" && !encryption, el => el.child(grouped ? div().w(size).flex_none()
          : senderAvatar(r, name, size, colors, t)))
        .child(body)
        .when(!chatCard && sideClock && !grouped && !stateNotice, el => el.min_h((compact ? 23 : 35) + Math.ceil(clockSize * 1.5)))
        .when(sideClock && !!clock, withClock)
        .when(gutter && !!receipt, el => withReceipt(encryption ? el : el.pr(112)))
        .when(!!tools, withTools);
    };
    const menuRow = takeMessageMenuRequest(room);
    if (menuRow) {
      this.target = menuRow; this.mode = ""; this.error = "";
      this.selection = null; this.canQuote = false;
    }
    const edit = messageEditDraft();
    if (this.mode === "Edit" && !edit?.rowId) {
      this.target = null; this.mode = "";
    }
    const focusEdit = edit?.rowId && takeMessageEditFocus(room, edit.eventId);
    if (edit?.rowId && (focusEdit || !this.target || this.mode === "Edit" && (this.eventId !== edit.eventId || this.target !== edit.rowId))) {
      this.mode = "Edit"; this.eventId = edit.eventId; this.target = edit.rowId; this.error = "";
      this.editMentions.openEdit(edit.eventId, edit.text, edit.roomMentions);
      if (focusEdit) this.editInput.focus();
    } else if (edit?.rowId && this.mode === "Edit") {
      this.editMentions.refreshEdit(edit);
    }
    if (this.target && (this.mode === "React" && !permissions()?.canReact
        || (this.mode === "Pin" || this.mode === "Unpin") && !permissions()?.canPin
        || this.mode === "Vote" && !permissions()?.canVote)) {
      this.target = null;
    }
    const pickerIndex = this.reactionPicker.target ? timelineIndex(this.reactionPicker.target) : null;
    const picker = this.reactionPicker.target && this.reactionPicker.render(
      pickerIndex === null ? null : timelineItem(pickerIndex), permissions(), colors);
    const index = this.target ? timelineIndex(this.target) : null;
    let target = index === null ? null : timelineItem(index);
    if (this.mode === "Options" && this.target && (target?.eventId !== this.eventId ||
        !messageActions(target, permissions(), false).includes("Options"))) this.target = target = null;
    const options = target && this.mode === "Options" && this.toolFocus.options(
      this.optionAnchor, target, permissions(), null, prefs, t, {
        close: (cx, restore) => {
          if (restore) this.focusedRow = target.id;
          this.target = null;
          cx.notify();
        },
        run: markerAction,
        prompt: (name, cx) => { this.target = target.id; this.choose(target, name, cx); },
      });
    const receiptIndex = showReadReceipts && !target && !picker && this.readers.row ? timelineIndex(this.readers.row) : null;
    const receiptEvent = receiptIndex === null ? null : timelineItem(receiptIndex);
    if (!receiptEvent?.readReceipts.length || receiptEvent.hiddenByPolicy) this.readers.close();
    const widgets = roomWidgets();
    if (!widgets?.pinned.length) this.widgetBar.tiles.open = null;
    const pins = pinnedPreviews();
    if (this.pinCount !== pins.length) {
      this.pinCount = pins.length;
      this.pinIndex = pins.length - 1;
    }
    const typing = navigation.historical || this.viewport?.atEnd === false ? [] : typingUsers();
    return v_flex().size_full().bg(colors.background).text_color(colors.text)
      .when(chatCard, el => el.border_l(1).border_color(colors.panelDivider))
      .on_action("first-message", (_, cx) => { this.timelineEdge = "first"; cx.notify(); })
      .on_action("oldest-unread", (_, cx) => markerAction(cx, () => openReadMarker(room), false))
      .when(!this.target, el => el.on_action("dismiss-read-marker", (_, cx) =>
        this.readers.row ? this.readers.close(cx, true) : markerAction(cx, () => dismissReadMarker(room), false)))
      .on_action("page-up", (_, cx) => { this.page = (this.page ?? 0) - 1; cx.notify(); })
      .on_action("page-down", (_, cx) => { this.page = (this.page ?? 0) + 1; cx.notify(); })
      .on_action("latest-message", (_, cx) => latest(cx, false))
      .when(!!widgets?.pinned.length, el => el.id("timeline-with-widgets").on_size_change(({height}, cx) => {
        if (this.widgetBar.availableHeight !== height) { this.widgetBar.availableHeight = height; cx.notify(); }
      }).child(this.widgetBar.render(room, widgets, prefs, t)))
      .when(pins.length > 0, el => el.child(pinBanner(pins, this.pinIndex, prefs, t, (pin, cx) => {
        if (selectedRoom() !== room) return;
        this.pinIndex = (this.pinIndex + pins.length - 1) % pins.length;
        markerAction(cx, () => openTimelineEvent(room, pin.eventId), false);
        cx.notify();
      })))
      .when(!group && !navigation.atStart, el => el.child(Button.new("older").accessibility_label(t("Load earlier messages"))
        .cursor_pointer().justify_start().px(16).py(5).text_size(12).focus(d => d.bg(colors.selected))
         .on_click(() => loadEarlier(room)).child(t("Load earlier messages"))))
      .child(div().flex_1().min_h(0).relative()
        .when(compactRoom && !navigation.historical && !typing.length, el => el.mb(Math.round(10 * scale)))
        .id("timeline-viewport").on_size_change(({width}, cx) => {
          if (width !== this.listWidth) { this.listWidth = width; cx.notify(); }
        })
        .child(list(id, length, i => {
          const index = itemAt(i);
          return typeof index === "number" ? timelineItem(index)?.id ?? String(index) : index;
        }, row,
             {followTail: true, firstIndex: this.firstIndex ?? 0, scrollTo, viewportFraction: navigated && navigation.target ? navigation.viewportFraction : 0,
                page:this.page ?? 0, dwell}).size_full()
             .on_visible_range((range, cx) => {
               if (this.room === room && this.generation === navigation.generation) {
                 reportTimelineViewport(range.first, range.last, range.atEnd);
                 this.viewport = range;
                 cx.notify();
               }
             })
              .when(reading, el => el.on_last_visible_item((key, cx) => readPosition(key, cx, readThrough)))
              .on_focused_item((key, cx) => {
                if (key && key !== this.focusedRow) this.hoveredRow = null;
                this.focusedRow = key;
                cx.notify();
              })
              .on_item_hover((key, hovered, cx) => {
                if (!hovered && key !== this.hoveredRow) return;
                this.hoveredRow = hovered ? key : null;
                cx.notify();
              })
                .on_item_click((id, cx, bounds) => {
                 if (id.startsWith("https://matrix.to/#/") || id.startsWith("matrix:")) {
                   cx.spawn(async cx => {
                     try { await openMatrixLink(id); } catch (error) { this.navError = String(error); }
                     cx.notify();
                   });
                   return;
                 }
                  if (seekWithArrow(room, id)) return;
                  if (id.startsWith("vote:")) {
                    if (this.busy || this.target || selectedRoom() !== room) return;
                    markerAction(cx, () => activatePollVote(permissions(), id, key => {
                      const index = timelineIndex(key);
                      return index === null ? null : timelineItem(index);
                    }), false);
                    return;
                  }
                  if (this.toolFocus.move(id, cx)) return;
                  if (id.startsWith("message-tool:")) {
                    if (this.busy || this.target || selectedRoom() !== room) return;
                    const [key, name] = JSON.parse(id.slice("message-tool:".length));
                    const index = timelineIndex(key), item = index !== null && timelineItem(index);
                    if (!messageActions(item, permissions(), false).includes(name)) return;
                    this.hoveredRow = null;
                    const action = immediateAction(item, room, name);
                    if (action) return markerAction(cx, action, false);
                    if (name === "Reply in thread" && hasRoomPanel()) {
                      markerAction(cx, () => openThread(room, item.threadRoot || item.eventId), false);
                      return;
                    }
                    this.selection = null; this.canQuote = false; this.target = key;
                    if (name === "Options") {
                      this.mode = name; this.eventId = item.eventId;
                      this.optionAnchor = this.toolFocus.openOptions(bounds, cx);
                    } else this.choose(item, name === "Reply in thread" ? "Thread" : name, cx);
                    return;
                  }
                  if (id.startsWith("open-thread:")) {
                    if (isGuest()) openSettings("register");
                    else markerAction(cx, () => openThread(room, id.slice("open-thread:".length)), false);
                    return;
                  }
                  if (id === "open-pins") {
                    if (selectedRoom() === room && hasRoomPanel()) showRoomPanel("pins");
                    return;
                  }
                  if (id.startsWith("pin-event:")) {
                    if (selectedRoom() === room) markerAction(cx, () => openTimelineEvent(room, id.slice(10)), false);
                    return;
                  }
                  if (id.startsWith("add-reaction:") || id.startsWith("tool-react:")) {
                    if (this.busy || selectedRoom() !== room || this.target && id.startsWith("tool-react:")) return;
                    this.hoveredRow = null;
                    this.toolFocus.openReaction(id, bounds, cx, this.reactionPicker, (row, emoji, cx) => {
                      markerAction(cx, () => toggleReaction(room, row, emoji), false);
                      focusComposer(room);
                    }, key => { this.focusedRow = key; });
                    return;
                  }
                  if (id.startsWith("show-reactions:")) {
                    this.expandedReactions.add(id.slice("show-reactions:".length));
                    cx.notify();
                    return;
                  }
                  if (id.startsWith("reaction:")) {
                    markerAction(cx, () => activateReaction(room, id), false);
                    return;
                  }
                  if (id.startsWith("time:")) {
                    const index = timelineIndex(id.slice(5));
                    const event = index === null ? null : timelineItem(index)?.eventId;
                    if (event) markerAction(cx, () => openTimelineEvent(room, event), false);
                    return;
                  }
                 if (id.startsWith("edits:")) {
                   if (selectedRoom() !== room || target || picker) return;
                   this.readers.close();
                   openMessageEdits(room, id.slice(6));
                   return;
                 }
                 if (id.startsWith("readers:")) {
                   if (!target && !picker && showReadReceipts) this.readers.open(id.slice(8), bounds, cx);
                   return;
                 }
                 if (id.startsWith("sender:")) {
                   cx.spawn(async () => { await openProfile(id.slice(7)); });
                   return;
                 }
                 if (id.startsWith("ban-name:")) {
                   const key = id.slice(9);
                   if (!this.revealedBans.delete(key)) this.revealedBans.add(key);
                   cx.notify();
                   return;
                 }
                 if (id.startsWith("open-image:")) { openImage(room, id.slice(11)); return; }
                if (this.spoilers.toggle(id, cx) || this.linkPreviews.toggle(id, cx, room)) return;
                if (id === "view-room-picture") { openRoomAvatar(room); return; }
                if (id === "intro-avatar") {
                  if (info?.access.canEditAvatar) openRoomSettings(room, "avatar");
                  return;
                }
                if (id === "intro-enable") {
                 if (info?.access.canEnableEncryption) openRoomSettings(room, "security");
                 return;
               }
              const action = group?.actions.get(id);
              if (action) {
                if (action.target) { this.invite = new InviteForm(action.target); cx.notify(); }
                else openRoomSettings(room, "topic");
                return;
              }
              if (group && id === group.summary) {
                this.showCreation = !group.open; cx.notify(); return;
              }
              if (group && id === group.creator.id && info) {
                if (info.dmPartner) cx.spawn(async () => { await openProfile(info.dmPartner); });
                else if (hasRoomPanel()) showRoomPanel("info");
                return;
              }
              const i = timelineIndex(id), item = i === null ? null : timelineItem(i);
               if (item?.hiddenByPolicy && item.eventId) {
                 cx.spawn(async cx => {
                   try { await revealPolicyMessage(room, item.eventId); }
                   catch (e) { this.navError = String(e); }
                   cx.notify();
                 });
                 } else if (item?.attachment?.audio && item.eventId) {
                   toggleAudio(room, item.eventId);
                 } else if (item?.attachment?.video && item.eventId) {
                   this.video.open(cx, room, item.eventId);
                 } else if (item?.poll && item.eventId && !item.poll.ended) {
                  if (isGuest()) { openSettings("register"); return; }
                  if (!permissions()?.canVote) return;
                 this.target = id; this.mode = "Vote"; this.error = "";
                this.choices = new Set(item.poll.answers.filter(a => a.selected).map(a => a.id));
                cx.notify();
              } else if (item?.sender && !item.location) cx.spawn(async () => { await openProfile(item.sender); });
            })
             .on_item_secondary_click((key, event, cx) => {
              if (this.busy) return;
              const i = timelineIndex(key);
               if (i !== null && timelineItem(i)?.sender && !timelineItem(i).hiddenByPolicy && !timelineItem(i).pollEnd) {
                 this.selection = event.selection;
                 const source = this.selection?.row == null ? null : itemAt(this.selection.row);
                 this.canQuote = typeof source === "number" && timelineItem(source)?.message && !!this.selection.text.trim();
                 this.target = key; this.mode = ""; this.error = ""; cx.notify();
              }
            }))
           .child(Scrollbar.vertical(id).absolute().inset_0())
           .when(markerAbove, el => {
             const button = (label, size, glyph, action) => Button.new(label)
               .accessibility_label(label).tooltip(label).cursor_pointer().w(size).h(size).rounded(size / 2)
               .items_center().justify_center().bg(colors.background).border(1).border_color(colors.muted)
               .text_color(colors.muted).focus(b => b.border_color(colors.accent))
               .on_click((_, cx) => { cx.stop_propagation(); markerAction(cx, action, true); }).child(glyph);
             return el.child(v_flex().absolute().right(24).top(24).items_center().gap(5)
               .child(button("Jump to first unread message", 38, "⌃", () => openReadMarker(room)))
               .child(button("Mark all as read", 18, "×", () => dismissReadMarker(room, false))));
           })
           .when(navigation.historical || this.viewport?.atEnd === false, el => {
             const summary = info ?? rooms().find(r => r.id === room);
             const label = t("Scroll to most recent messages");
             const unread = navigation.received - this.receivedAtEnd;
             return el.child(v_flex().absolute().right(24).bottom(12).w(38).h(50).items_center()
               .child(Button.new("jump-to-bottom").w(38).h(38).rounded(19)
                 .accessibility_label(label).tooltip(label).cursor_pointer().bg(colors.background)
                 .border(1).border_color(colors.muted).text_color(colors.muted)
                 .focus(b => b.border_color(colors.accent)).on_click((_, cx) => { cx.stop_propagation(); latest(cx, true); })
                 .child("⌄"))
               .when(unread > 0, b => b.child(div().absolute().top(26).px(4).rounded(8).text_size(12)
                 .font_bold().bg(summary?.mentions ? colors.critical : colors.muted).text_color(colors.background)
                 .role("status").accessibility_label(`${unread} new ${unread === 1 ? "message" : "messages"}`).child(String(unread)))));
           })
          .when(!navigation.historical && roomEffects().length > 0, el => el.child(div().absolute().inset_0().child(this.effects)))
          .when(layout === "irc", el => el.child(this.senderDivider(room, nameLeft + nameWidth, nameWidth, maxNameWidth, colors))))
        .when(status === "offline", el => el.child(offlineBanner(prefs, t)))
        .when(chatCard && !typing.length, el => el.child(div().h(16).flex_none()))
        .when(typing.length > 0, el => el.child(typingIndicator(typing, member, prefs, t, chatCard)))
        .when(!!this.widthError, el => el.child(this.widthError))
        .when(navigation.historical, el => {
          const button = (text, action) => Button.new(text).accessibility_label(t(text)).p(5).rounded(4)
            .cursor_pointer().focus(el => el.bg(colors.selected)).hover(el => el.bg(colors.field))
            .child(t(text)).on_click((_, cx) => {
            if (this.navigating) return;
            this.navigating = true; this.navError = "";
            cx.spawn(async cx => {
              try { await action(room); } catch (error) { this.navError = String(error); }
              this.navigating = false; cx.notify();
            });
          });
          return el.child(h_flex().gap(8)
            .when(!navigation.atEnd, bar => bar.child(button("Later messages", loadLaterHistory)))
            .child(button("Return to live", returnToLive)));
        })
        .when(!!this.navError, box => box.child(this.navError))
       .when(edit && !edit.rowId, el => el.child(h_flex().flex_wrap().items_center().gap(6).px(8)
         .child("Unfinished message edit")
          .child(Button.new("find-edit").accessibility_label("View edited message").child("View edited message").on_click((_, cx) => {
            cx.spawn(async cx => {
              try {
                await openTimelineEvent(room, edit.eventId);
                this.editError = messageEditDraft()?.rowId ? null : {event:edit.eventId, text:"This message can no longer be edited."};
              } catch (error) { this.editError = {event:edit.eventId, text:String(error)}; }
              if (selectedRoom() === room && messageEditDraft()?.eventId === edit.eventId) cx.notify();
            });
          }))
          .child(Button.new("copy-edit").accessibility_label(t("Copy full edit")).child(t("Copy full edit")).on_click((_, cx) => cx.write_to_clipboard(edit.text)))
          .child(Button.new("discard-edit").accessibility_label("Discard edit").child("Discard edit").on_click(() => setMessageEditDraft(room, edit.eventId, null)))
          .when(this.editError?.event === edit.eventId, bar => bar.child(this.editError.text))))
       .when(!!target, el => el.child(options || this.actions(target, colors, t, cx)))
       .when(!!picker, el => el.child(picker))
       .when(!!this.readers.row, el => el.child(this.readers.render(receiptEvent, member, prefs, t)));
  }
}
