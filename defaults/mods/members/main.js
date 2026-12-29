import { View, div, list, image, svg } from "gpui-kit";
import { translator } from "./language.js";
import { panelButton, panelHeader } from "./panel-header.js";
import { actionMenu } from "./action-menu.js";
import { widgetRemoval } from "./widget-removal.js";
import { accountMenuActions, isGuest, openSettings, roomListPage, selectedDmTrust } from "chatrix";
import { Button, Toggle, Popup, Popover, v_flex, h_flex, InputState, Input, TextView, TextareaState, Textarea, Scrollbar, ScrollHandle } from "gpui-base";
import { Formatting } from "./formatting.js";
import { quotedSelection } from "./format.js";
import { Spoilers, messageSummary, plainMessage } from "./spoilers.js";
import { ComposerLinkPreview, LinkPreviews } from "./link-previews.js";
import { hasWidgetPanel, loadRoomWidget, maximiseRoomWidget, openIntegrationManager, openRoomWidget, openWidgetEvent, revokeRoomWidgetLoad, setRoomWidgetPinned } from "chatrix";
import { takeWidgetScreenshot, widgetScreenshotEvent } from "chatrix";
import { linkPreviews, setLinkPreviewsHidden } from "chatrix";
import { avatar, memberAvatar, senderAvatar, senderName, widgetAvatar } from "./avatar.js";
import { timelinePicture } from "./picture.js";
import { InviteForm } from "./invite.js";
import { audioControl, seekWithArrow, VideoPlayer } from "./audio.js";
import { toggleAudio, roomLink, threadLink, markUnread, openRoomShare, openRoomExport, showRoomSearch, reportRoom, reportNotice, leaveRoom,
  messageLink, openMessageSource, openMessageShare, toggleReaction, replyTo, editText, redactMessage, reportMessage, retryMessage, retryReactions, cancelMessage, setIgnored } from "chatrix";
import { MentionCompletion, roomTokens } from "./mentions.js";
import { continuesMessage, dateDivider, editedMarker, eventClock } from "./timestamp.js";
import { messageReceipts, ReaderMenu } from "./receipts.js";
import { openForward, openMessageEdits } from "chatrix";
import { EmojiPicker, EmojiChoices, ReactionPicker, activateReaction } from "./emoji.js";
import { immediateAction, messageActions, messageFooter, messageTools, MessageToolFocus, verificationCard } from "./message-tools.js";
import { ComposerMenu, composerControls, encryptionWarning, mapLink, mapUrl, postingNotice, submitComposer } from "./share.js";
import { activatePollVote, pollCard, voteChoices } from "./poll.js";
import { voteInPoll, endPoll } from "chatrix";
import { openStickerPicker } from "chatrix";
import { roomWidgets, removeRoomWidget, publishRoomWidgetLayout, messageEditDraft, setMessageEditDraft, takeMessageEditFocus } from "chatrix";
import { bindEditKeys, editKey } from "./edit-navigation.js";
import { messageSpoilers, openImage, openRoomAvatar, openMatrixLink, takeMessageMenuRequest } from "chatrix";
import { members, invitedMembers, thirdPartyInvites, revokeThirdPartyInvite, openProfile, contacts, contactLabel, searchPeople, presentation, avatarFallback, threadActivity, formatTimestamp,
  roomPanel, showRoomPanel, closeRoomPanel, rooms, selectedRoom, setFavourite, pinnedMessages, setMessagePinned, unpinAllMessages, openRoomSettings,
  roomThreads, setThreadListFilter, loadMoreThreads, openThread, threadConversation, loadEarlierReplies, draftRoomMentions, readThrough, connection,
  roomFiles, loadEarlierFiles, downloadAttachment, thumbnail, mediaPreviewVisible, mediaPreviewOverride, setMediaPreview, openTimelineEvent, revealPolicyMessage,
  attachment, chooseAttachment, discardAttachment } from "chatrix";

const infoIcons = {favourite:"favourite", invite:"invite-person", people:"people", threads:"threads-outline",
  pins:"pin", files:"files", extensions:"extensions", "copy-link":"permalink", share:"share", polls:"poll",
  "export-chat":"download", "room-settings":"settings", "report-room":"alert-outline", "leave-room":"leave"};

export default class Members extends View {
  init(_, cx) {
    this.composerMenu = new ComposerMenu(cx);
    this.memberFocus = cx.focus_handle();
    this.infoFocus = Object.fromEntries(Object.keys(infoIcons).map(id => [id, cx.focus_handle()]));
    this.infoScroll = ScrollHandle.new();
    cx.bind_keys(["up", "down", "home", "end"].map(keystroke =>
      ({keystroke, action:"member-" + keystroke, context:"ChatrixPeople"})));
    this.filterItems = [cx.focus_handle(), cx.focus_handle()];
    this.optionItems = Array.from({length:5}, () => cx.focus_handle());
    this.widgetCancel = cx.focus_handle();
    this.widgetTrigger = cx.focus_handle();
    cx.bind_keys(["escape", "tab", "shift-tab"].map(keystroke =>
      ({keystroke, action:"dismiss-widget-menu", context:"ChatrixWidgetMenu"})));
    cx.bind_keys([{keystroke:"escape", action:"cancel-widget-removal", context:"WidgetRemoval"}]);
    this.pinCancel = cx.focus_handle();
    this.pinTrigger = cx.focus_handle();
    cx.bind_keys([{keystroke:"escape", action:"cancel-pin-action", context:"PinAction"}]);
    this.threadScroll = ScrollHandle.new();
    this.readers = new ReaderMenu(cx);
    this.unpinButton = cx.focus_handle();
    this.cancelUnpin = cx.focus_handle();
    cx.bind_keys([{keystroke:"escape", action:"cancel-unpin-all", context:"UnpinAll"}]);
    this.video = new VideoPlayer();
    cx.bind_keys([{keystroke:"secondary-shift-u", action:"attach-thread-file", context:"ChatrixThread"}]);
    cx.bind_keys([{keystroke:"secondary-;", action:"thread-stickers", context:"ChatrixThread"}]);
    cx.bind_keys([{keystroke:"escape", action:"cancel-thread-edit", context:"ChatrixThreadEdit > Input"}]);
    bindEditKeys(cx, "ChatrixThreadEdit", true);
    this.reply = TextareaState.new();
    this.formatting = new Formatting(this.reply, cx, "Thread text formatting");
    this.editReply = TextareaState.new({rows:2, placeholder:"Edit reply…"});
    this.editMentions = new MentionCompletion(this.editReply, cx, true);
    this.editReply.set_submit_on_enter(true);
    this.editReply.on("submit", (event, cx) => {
      if (event.shift || this.threadMenu?.prompt !== "Edit" || this.editMentions.complete()) return;
      if (!event.secondary && presentation().ctrlEnterToSend) this.editReply.replace("\n");
      else this.saveEdit(cx);
    });
    this.directReply = TextareaState.new({rows:2});
    this.directMentions = new MentionCompletion(this.directReply, cx, true);
    this.directReply.set_submit_on_enter(true);
    this.directReply.on("submit", (event, cx) => {
      if (event.shift || this.threadMenu?.prompt !== "Reply" || this.directMentions.complete()) return;
      if (!event.secondary && presentation().ctrlEnterToSend) this.directReply.replace("\n");
      else this.sendDirectReply(cx);
    });
    this.editReply.on("change", (_, cx) => {
      const menu = this.threadMenu;
      if (menu?.prompt === "Edit" && menu.root === this.replyRoot && this.replyRoom === selectedRoom()) {
        this.editMentions.saveEdit(this.replyRoom);
      }
      cx.notify();
    });
    this.replyPreview = new ComposerLinkPreview();
    this.mentions = new MentionCompletion(this.reply, cx);
    this.emoji = new EmojiPicker(this.reply, cx);
    this.reactionPicker = new ReactionPicker(cx);
    this.toolFocus = new MessageToolFocus(cx, "ThreadMessageOptions");
    this.reactions = new EmojiChoices((emoji, cx) => {
      const menu = this.threadMenu;
      if (!menu?.reacting || this.busy) return;
      const room = this.replyRoom;
      this.run(cx, async () => {
        await toggleReaction(room, menu.key, emoji);
        if (this.threadMenu === menu) this.threadMenu = null;
      });
    }, cx);
    this.reply.set_auto_grow(1, 4);
    this.reply.set_submit_on_enter(true);
    this.reply.on("change", () => {
      if (this.replyRoot && this.replyRoom === selectedRoom()) {
        this.mentions.saveDraft(this.replyRoom, this.replyRoot);
      }
    });
    this.reply.on("submit", (event, cx) => {
      if (event.shift) return;
      if (this.mentions.complete()) return;
      if (!event.secondary && presentation().ctrlEnterToSend) this.reply.replace("\n");
      else this.sendReply(cx);
    });
    this.search = InputState.new({});
    this.search.on("change", (_, cx) => { this.focusedMember = null; this.results = []; this.error = ""; cx.notify(); });
    this.search.on("submit", (_, cx) => {
      const query = this.search.value().trim();
      if (!query) return;
      const scope = this.panelScope;
      cx.spawn(async cx => {
        try {
          const results = await searchPeople(query);
          if (scope === this.panelScope && query === this.search.value().trim()) this.results = results;
        } catch (err) {
          if (scope === this.panelScope && query === this.search.value().trim()) this.error = String(err);
        }
        cx.notify();
      });
    });
  }
  panelHeader(prefs, t, title, options, back = "info") {
    const backLabel = {threads:"All threads", people:"Back to People", info:"Back to room info", extensions:"Back to Extensions"}[back];
    return panelHeader(prefs, title, {
      backLabel:t(backLabel), options, closeLabel:t("Close"), close:() => closeRoomPanel(),
      back:cx => {
        if (back !== "people") return showRoomPanel(back);
        this.thirdPartyEvent = null; this.error = ""; this.memberFocus.focus(); cx.notify();
      },
    }).mx(-12);
  }
  peopleHeader(room, count, totalRows, {colors, fontDelta}, t, guest) {
    const large = totalRows >= 20;
    const search = large || this.findPeople || !!this.search.value();
    const toggle = !large && panelButton(search ? "close" : "search",
      t(search ? "Close member search" : "Search room members"), colors, cx => {
        if (search) this.clearPeopleSearch();
        else { this.findPeople = true; this.search.focus(); }
        cx.notify();
      }, "search-members");
    const label = count === 0 ? t("No matches") : this.search.value().trim() ? t("Results: {count}", {count})
      : count === 1 ? t("1 Member") : t("{count} Members", {count});
    this.search.set_placeholder(t("Search room members"));
    return v_flex().flex_none()
      .child(this.panelHeader({colors, fontDelta}, t, t("People"), toggle))
      .when(search || !guest, el => el.child(h_flex().mt(24).ml(-12).mr(-2).px(search ? 16 : 0)
        .gap(12).items_center().justify_center()
        .when(search, row => row.child(Input.new(this.search).flex_1().min_w(0).h(36).px(8).rounded(18).bg(colors.field)))
        .when(!guest, row => row.child(Button.new("invite").accessibility_label(t("Invite"))
          .tooltip(t(room.canInvite ? "Invite" : "You do not have permission to invite users"))
          .disabled(!room.canInvite).h(36).w(search ? 36 : 288).max_w_full().flex_none()
          .items_center().justify_center().gap(8).rounded(18).border(1).border_color(room.canInvite ? colors.buttonBorder : colors.border)
          .text_color(room.canInvite ? colors.text : colors.muted).font_medium().text_size(15 + fontDelta)
          .when(room.canInvite, b => b.cursor_pointer().hover(h => h.bg(colors.field)).focus(h => h.border_color(colors.accent)))
          .on_click((_, cx) => { this.invite = new InviteForm(room.id); cx.notify(); })
          .child(svg("shipped/icons/invite-person.svg").w(20).h(20))
          .when(!search, b => b.child(t("Invite")))))))
      .child(div().role("status").accessibility_label(label).ml(-12).mr(-2).pl(16).pt(24).pb(8)
        .border_b(1).border_color(colors.panelDivider).text_color(colors.muted).font_semibold()
        .text_size(13 + fontDelta).line_height(`${20 + fontDelta}px`).child(label));
  }
  clearPeopleSearch() {
    this.findPeople = false;
    this.focusedMember = null;
    this.thirdPartyEvent = null;
    this.results = [];
    this.search.set_value("");
    this.error = "";
  }
  threadActions(room, root, prefs, t) {
    const open = this.threadOptions === root;
    const toggle = (show, cx) => { this.threadOptions = show ? root : null; cx.notify(); };
    const actions = [];
    if (!hasWidgetPanel() || !roomWidgets()?.maximised) {
      actions.push(["View in room", "visible", cx => this.run(cx, () => openTimelineEvent(room, root))]);
    }
    actions.push(["Copy link to thread", "permalink", cx => this.run(cx, async task =>
      task.write_to_clipboard(await threadLink(room, root)))]);
    return Popover.new("thread-options").open(open).on_open_change(toggle).anchor("top_right").track_focus(this.optionItems[0])
      .trigger(panelButton("more", t("Thread options"), prefs.colors, (cx, event) => {
        if (event.source !== "mouse") toggle(!open, cx);
      }, "open-thread-options").when(open, el => el.bg(prefs.colors.field)))
      .content(actionMenu(actions, this.optionItems, cx => toggle(false, cx), prefs, t));
  }
  widgetOptions(room, widgets, widget, prefs, t, card = false) {
    const scope = this.panelScope;
    const {colors} = prefs;
    const {id, name, eventId} = widget;
    const screenshot = (card || scope.options === eventId) && widgetScreenshotEvent() === eventId;
    if (!widgets.canEdit && !widget.canRevokeLoad && !screenshot) {
      if (scope.options === eventId) scope.options = null;
      return null;
    }
    const size = card ? 28 : 24;
    const trigger = Button.new("more-" + id).accessibility_label(card ?
      t("Widget options: {name}", {name}) : t("Extension options: {name} {id}", widget))
      .w(size).h(card ? size : 40).cursor_pointer().items_center().justify_center()
      .text_color(colors.secondaryIcon).when(card, el => el.rounded(14))
      .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
      .child(svg("shipped/icons/more.svg").w(size - 8).h(size - 8));
    const open = scope.options === eventId;
    const close = (cx, restore = true) => {
      if (scope.options !== eventId) return;
      scope.options = null;
      if (restore) this.widgetTrigger.focus();
      cx.notify();
    };
    const entry = div().relative().flex_none().id("options-" + eventId)
      .on_hover(over => {
        if (over) scope.hovered = eventId;
        else if (scope.hovered === eventId) scope.hovered = null;
      })
      .child(trigger.when(!open, el => el.tooltip(t("Options")))
        .when(scope.trigger === eventId, el => el.track_focus(this.widgetTrigger))
        .on_click((_, cx) => {
          if (open) return close(cx);
          scope.trigger = scope.options = eventId;
          this.optionItems[0].focus();
          cx.notify();
        }));
    if (!open) return entry;
    const actions = [];
    if (widgets.maximised === id) actions.push(["Minimise", null, cx => this.run(cx, () => setRoomWidgetPinned(room, id, false))]);
    if (screenshot) actions.push(["Take screenshot", null, cx => this.run(cx, () => takeWidgetScreenshot(room, eventId))]);
    if (widget.canEditInManager) actions.push(["Edit", null, () => openIntegrationManager(room, eventId)]);
    if (widget.canRevokeLoad) actions.push(["Revoke permissions", null, cx => this.run(cx, () => revokeRoomWidgetLoad(room, id, eventId))]);
    if (widgets.canEdit) actions.push(["Remove for everyone", null, cx => {
      scope.removal = eventId; this.error = ""; this.widgetCancel.focus(); cx.notify();
    }]);
    // Align the menu with the top of the trigger, 8 px to its left.
    return entry.child(Popup.new("widget-menu", div()).absolute().top(0).right(size + 8).anchor("top_right")
      .content(actionMenu(actions, this.optionItems, close, prefs, t)
        .key_context("ChatrixWidgetMenu").on_action("dismiss-widget-menu", (_, cx) => close(cx))
        .on_mouse_down_out((_, cx) => {
          if (scope.hovered !== eventId) close(cx, false);
        })));
  }
  pinMenu(room, row, canUnpin, prefs, t) {
    const anchor = this.pinOptions;
    const close = (cx, restore = true) => {
      if (this.pinOptions !== anchor) return;
      this.pinOptions = null;
      if (restore) this.pinTrigger.focus();
      cx.notify();
    };
    const actions = [["View in timeline", "visible", cx => this.run(cx, () => openTimelineEvent(room.id, row.eventId))]];
    if (canUnpin) actions.push(["Unpin", "unpin", cx => this.run(cx, () => setMessagePinned(room.id, row.eventId, false))]);
    if (!isGuest() && !this.unpinReview && !row.hiddenByPolicy) {
      if (row.message && !row.verificationRecipient) actions.push(["Forward", "forward", () => openForward(room.id, row.id)]);
      if ((row.message || row.poll) && (row.own ? room.canRedactOwn : room.canRedactOthers)) {
        actions.push(["Delete", "delete", cx => {
          this.pinAction = {room:room.id, id:row.id, reason:TextareaState.new({rows:2, placeholder:t("Reason (optional)")})};
          this.pinCancel.focus();
          cx.notify();
        }]);
      }
    }
    return Popup.new("pin-menu", div()).absolute().anchor("top_right")
      .anchor_position(anchor.x + anchor.width, anchor.y + anchor.height + 4)
      .content(actionMenu(actions, this.optionItems, close, prefs, t).on_mouse_down_out((_, cx) => close(cx, false)));
  }
  attachmentControls(el, room, row, preview, download, colors, t) {
    const file = row.attachment;
    return el
      .when(!!preview && !file?.video, el => el.child(preview))
      .when(!!file?.video, el => el.child(Button.new("video-" + row.id).item_action("play:" + row.id)
        .accessibility_label(t("Play video: {name}", {name:file.name})).cursor_pointer()
        .flex_col().items_start().max_w_full().gap(4).focus(b => b.bg(colors.selected))
        .when(!!preview, b => b.child(preview)).child(this.video.render(row, colors, t("Play video")))))
      .when(!!file?.audio, el => el.child(audioControl(row, room.id, colors, "play:" + row.id)))
      .when(!!download, el => el.child(Button.new("download-" + row.id).item_action("download:" + row.id)
        .accessibility_label(t("Download") + " " + file.name).cursor_pointer().max_w_full().gap(6).items_center()
        .justify_start().text_color(colors.accent).focus(b => b.bg(colors.selected))
        .child(svg("shipped/icons/download.svg").w(16).h(16).flex_none())
        .child(div().truncate().child(file.name))));
  }
  attachmentAction(room, row, key, cx) {
    if (key.startsWith("play:") && row.attachment?.audio) toggleAudio(room.id, row.eventId);
    else if (key.startsWith("play:") && row.attachment?.video) this.video.open(cx, room.id, row.eventId);
    else if (key.startsWith("download:")) this.run(cx, () => downloadAttachment(room.id, row.eventId));
  }
  fileTile(room, row, prefs, t) {
    const {colors, fontDelta, lowBandwidth} = prefs;
    const name = contactLabel(row.sender) || row.name || row.sender;
    const caption = messageSummary(row);
    const time = row.timestamp != null && formatTimestamp(row.timestamp);
    const preview = (row.image || row.attachment.video) && mediaPreviewVisible(room.id, row.sender, row.eventId)
      && timelinePicture(room.id, row, false, prefs, {
        maxWidth:239, maxHeight:150, label:t("Open image from Files: {caption}", {caption}),
      });
    const jump = t("View in timeline: {name}", {name:row.attachment.name});
    return v_flex().flex_none().gap(8).text_size(15 + fontDelta)
      .child(h_flex().items_center().gap(8)
        .child(avatar(lowBandwidth ? null : row.avatar, name, row.sender, 32))
        .child(div().min_w(0).flex_1().truncate().font_semibold()
          .text_color(avatarFallback(row.sender, name).foreground).child(name))
        .child(Button.new("time-" + row.id).item_action("time:" + row.id).cursor_pointer()
          .accessibility_label(jump).tooltip(time ? `${time.date} ${time.clock}` : jump)
          .hover(el => el.underline()).focus(el => el.bg(colors.selected)).text_color(colors.muted)
          .text_size(12 + fontDelta).child(time ? time.clock : t("View in timeline"))))
      .when(caption !== row.attachment.name, el => el.child(div().child(caption)))
      .child(this.attachmentControls(v_flex().items_start().gap(8), room, row, preview, true, colors, t));
  }
  pinTile(room, row, prefs, t) {
    const {colors, fontDelta, lowBandwidth} = prefs;
    const name = contactLabel(row.sender) || row.name || row.sender;
    const html = row.formattedBody;
    const file = row.attachment;
    const preview = (row.image || file?.video) && mediaPreviewVisible(room.id, row.sender, row.eventId)
      && timelinePicture(room.id, row, false, prefs, {
        maxWidth:239, maxHeight:150, label:t("Open pinned image: {name}", {name:html ? file.name : row.body}),
      });
    const download = file && (!row.image || file.video);
    const caption = (!preview && !download) || (!row.sticker && (html || row.body !== file.name));
    return h_flex().id(row.id).flex_none().items_start().gap(16).text_size(15 + fontDelta)
      .child(avatar(lowBandwidth ? null : row.avatar, name, row.sender, 32))
      .child(v_flex().min_w(0).flex_1().gap(4)
        .child(h_flex().items_center().gap(4)
          .child(div().id("pin-sender-" + row.id).tooltip(name).truncate().min_w(0).flex_1()
            .font_semibold().text_color(avatarFallback(row.sender, name).foreground).child(name))
          .child(Button.new("pin-options-" + row.id).item_action("options:" + row.id, true)
            .accessibility_label(t("Open menu")).tooltip(t("Open menu")).cursor_pointer()
            .w(24).h(24).flex_none().rounded(12).items_center().justify_center().text_color(colors.muted)
            .when(this.pinFocus === row.id, el => el.track_focus(this.pinTrigger))
            .when(this.pinOptions?.id === row.id, el => el.bg(colors.field))
            .hover(el => el.bg(colors.field)).focus(el => el.border(1).border_color(colors.accent))
            .child(svg("shipped/icons/more.svg").w(20).h(20))))
        .when(!!file || !!preview, el => this.attachmentControls(el, room, row, preview, download, colors, t))
        .when(!!caption && !row.poll, el => {
          if (row.verificationRecipient) return el.child(verificationCard(row, name, prefs, t));
          const text = html ? TextView.html("pin-text-" + row.id, messageSpoilers(html, []).html)
            .scrollable(false).text_size(15 + fontDelta).text_color(colors.text) : div().child(row.body);
          return el.child(row.edited ? h_flex().items_end().gap(4).child(text.min_w(0))
            .child(editedMarker(row, prefs, t)) : text);
        })
        .when(!caption && row.edited, el => el.child(h_flex().child(editedMarker(row, prefs, t))))
        .when(!!row.poll, el => el.child(pollCard(row, room.canVote && !isGuest(), prefs, t).mr(10)))
        .when(!!row.threadRoot && !isGuest() && !row.hiddenByPolicy, el => el.child(
          Button.new("pin-thread-" + row.id).accessibility_label(t("Reply to a thread message"))
            .cursor_pointer().justify_start().items_center().gap(8).text_size(13 + fontDelta).text_color(colors.muted)
            .focus(b => b.bg(colors.selected)).hover(b => b.text_color(colors.text))
            .item_action("thread:" + row.id)
            .child(svg("shipped/icons/threads.svg").w(20).h(20))
            .child(div().underline().child(t("Reply to a thread message")))))
        .when(row.hiddenByPolicy, el => el.child(Button.new("reveal-" + row.id).accessibility_label("Reveal message")
          .cursor_pointer().text_color(colors.accent).child("Reveal message")
          .item_action("reveal:" + row.id))));
  }
  emptyBackground(root, {theme}) {
    if (theme === "light-high-contrast" || theme.startsWith("custom-")) return root;
    return root.relative().overflow_hidden().child(svg("shipped/icons/empty-bloom.svg")
      .absolute().top(130).right(-310).w(775).h(642).text_color("#0dbd8b78"));
  }
  emptyPanel({colors, fontDelta}, icon, title, hint) {
    return v_flex().flex_none().items_center().gap(16).px(4).py(16)
      .child(div().w(56).h(56).rounded(8).p(12).bg(colors.eventCard).text_color(colors.text)
        .child(svg(`shipped/icons/${icon}.svg`).size_full()))
      .child(div().role("status").accessibility_label(title).text_center().font_semibold().mt(17).mb(33)
        .when(icon === "files", el => el.max_w(199))
        .text_size(16.5 + fontDelta).line_height(`${26 + fontDelta}px`).child(title))
      .child(div().text_center().text_size(14.75 + fontDelta).line_height(`${22.5 + fontDelta}px`).child(hint));
  }
  threadControls(room, mine, {colors, fontDelta}, t) {
    const options = [["All threads", "Shows all threads from current room"],
      ["My threads", "Shows all threads you've participated in"]];
    const current = Number(mine);
    const label = t("Show: {filter}", {filter:t(options[current][0])});
    const mark = t("Mark all as read");
    const open = this.filterMenu === room;
    const toggle = (show, cx) => { this.filterMenu = show ? room : null; cx.notify(); };
    const choices = v_flex().w(292).py(9).bg(colors.panel).text_color(colors.text).rounded(12).shadow_lg()
      .border(1).border_color(colors.border)
      .on_key_down((event, cx) => {
        if (!["home", "end", "up", "down"].includes(event.key)) return;
        const index = event.key === "home" ? 0 : event.key === "end" ? 1 : Number(this.filterItems[0].is_focused());
        this.filterItems[index].focus();
        cx.stop_propagation();
      })
      .children(options.map(([name, description], i) => Toggle.new("filter-" + i).pressed(i === current)
        .accessibility_label(t(name)).track_focus(this.filterItems[i]).cursor_pointer()
        .justify_start().items_start().pl(10).pr(10).py(10).text_size(13 + fontDelta).line_height(`${20 + fontDelta}px`)
        .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
        .on_change((_, cx) => {
          toggle(false, cx);
          if (i !== current) this.run(cx, () => setThreadListFilter(room, i === 1));
        })
        .child(div().w(20).flex_none().child(i === current ? "✓" : ""))
        .child(v_flex().min_w(0).child(div().font_semibold().child(t(name))).child(div().text_color(colors.muted).child(t(description))))));
    return h_flex().flex_none().items_center().mx(-12).px(16).min_h(60).border_b(1).border_color(colors.border)
      .child(panelButton("threads-read", mark, colors, cx => this.run(cx, () => markUnread(room, false))).disabled(!!this.busy))
      .child(div().w(1).h(28).ml(12).mr(8).bg(colors.border))
      .child(Popover.new("thread-filters").open(open).on_open_change(toggle).track_focus(this.filterItems[current])
        .trigger(Button.new("thread-filter").accessibility_label(label).cursor_pointer().gap(2).items_center()
          .rounded(4).pl(8).pr(4).py(3).text_size(13 + fontDelta).text_color(colors.muted)
          .when(open, el => el.bg(colors.field)).hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
          .on_click((event, cx) => { if (event.source !== "mouse") toggle(!open, cx); })
          .child(label).child(svg("shipped/icons/chevron-down.svg").w(20).h(20)))
        .content(choices));
  }
  threadRow(room, item, people, level, {colors, fontDelta, lowBandwidth}, t) {
    const person = people.get(item.sender);
    const name = contactLabel(item.sender) || person?.name || item.sender;
    const clock = formatTimestamp(item.timestamp);
    const latest = people.get(item.latestSender);
    const replyName = item.latestSender && (contactLabel(item.latestSender) || latest?.name || item.latestSender);
    const count = t(item.count === 1 ? "1 reply" : "{count} replies", {count:item.count});
    const unread = level && t({highlight:"Unread mention", notification:"Unread notification", activity:"Unread replies"}[level]);
    return Button.new(item.root).accessibility_label(t("Open thread: {body}", {body:item.body}))
      .flex_none().items_start().justify_start().w_full().p(8).gap(16).rounded(8).cursor_pointer()
      .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
      .on_click((_, cx) => this.run(cx, () => openThread(room, item.root)))
      .child(avatar(lowBandwidth ? null : person?.avatar, name, item.sender, 32))
      .child(v_flex().flex_1().min_w(0).text_size(13 + fontDelta).line_height(`${20 + fontDelta}px`)
        .child(h_flex().items_center().min_h(21 + fontDelta).gap(6)
          .child(div().min_w(0).flex_1().truncate().font_semibold().text_size(15 + fontDelta)
            .text_color(avatarFallback(item.sender, name).foreground).child(name))
          .when(!!unread, el => el.child(div().role("image").accessibility_label(unread).w(8).h(8).rounded(4)
            .bg(level === "highlight" ? colors.critical : level === "notification" ? colors.brand : colors.muted)))
          .when(!!clock, el => el.child(div().id("clock-" + clock.date + clock.clock).tooltip(clock.date + " " + clock.clock)
            .text_color(colors.muted).text_size(12 + fontDelta).child(clock.clock))))
        .child(div().truncate().child(item.body))
        .child(h_flex().mt(8).items_center().text_color(colors.muted)
          .child(svg("shipped/icons/threads.svg").w(18).h(18).flex_none())
          .child(div().role("status").accessibility_label(count).pl(8).pr(12).font_semibold().child(String(item.count)))
          .when(!!replyName, el => el.child(div().id("reply-" + replyName).flex_none().mr(8).tooltip(replyName)
            .child(avatar(lowBandwidth ? null : latest?.avatar, replyName, item.latestSender, 24))))
          .when(!!item.latest, el => el.child(div().min_w(0).truncate().child(item.latest)))));
  }
  sendDirectReply(cx) {
    const menu = this.threadMenu, room = this.replyRoom, text = this.directReply.value();
    if (menu?.prompt !== "Reply" || !text.trim() || menu.root !== this.replyRoot || room !== selectedRoom()) return;
    const positions = roomTokens(this.directReply);
    this.run(cx, async () => {
      await replyTo(room, menu.key, text, presentation().markdown, positions);
      if (this.threadMenu === menu) {
        this.threadMenu = null;
        this.reply.focus();
      }
    });
  }
  saveEdit(cx) {
    const menu = this.threadMenu;
    if (this.busy || menu?.prompt !== "Edit") return;
    const positions = this.editMentions.editTokens();
    if (!positions || messageEditDraft(menu.root)?.rowId !== menu.key) return;
    const pending = editText(this.replyRoom, menu.key, this.editReply.value(), presentation().markdown, positions, menu.eventId);
    this.run(cx, async () => {
      await pending;
      if (this.threadMenu === menu && !messageEditDraft(menu.root)) this.threadMenu = null;
    });
  }
  sendReply(cx) {
    const room = this.replyRoom, thread = this.replyRoot;
    if (!room || room !== selectedRoom() || !thread || this.busy || !this.mentions.prepareSend(room, thread)) return;
    const body = this.reply.value();
    const file = attachment(room, thread);
    if (!file && !body.trim()) return;
    const pending = submitComposer(this.mentions, room, body, file, thread);
    this.run(cx, () => pending);
  }
  reportForm(report, room, colors) {
    const control = (id, label, action) => Button.new(id).accessibility_label(label).disabled(!!this.busy)
      .p(6).rounded(6).cursor_pointer().hover(el => el.bg(colors.field))
      .on_click((_, cx) => action(cx)).child(label);
    const close = cx => { this.report = null; cx.notify(); };
    const form = v_flex().gap(10);
    if (report.sent) {
      return form.child("Report sent to your homeserver")
        .when(!!report.leaveVersion, el => el.child("Leave " + room.name + "?")
          .child(control("confirm-leave", "Confirm leave room", cx => {
            const version = report.leaveVersion;
            if (!version || this.report !== report || this.busy) return;
            report.leaveVersion = null;
            this.run(cx, async () => {
              await leaveRoom(report.roomId, version);
              if (this.report === report) this.report = null;
            });
          })))
        .child(control("close-report", report.leaveVersion ? "Stay in room" : "Done", close))
        .when(!!this.error, el => el.child(div().role("status").accessibility_label(this.error).child(this.error)));
    }
    return form.child(div().font_semibold().child("Report " + room.name))
      .child("Why are you reporting this room?")
      .child(Textarea.new(report.reason).disabled(!!this.busy).h(90).px(6).bg(colors.field))
      .child("Your homeserver administrator will receive this report.")
      .when(!!reportNotice(), el => el.child(TextView.html("report-notice", reportNotice()).scrollable(false).text_color(colors.text)))
      .child(control("leave-after-report", "Leave room: " + (report.leaveVersion ? "on" : "off"),
        cx => { report.leaveVersion = report.leaveVersion ? null : room.leaveVersion; cx.notify(); })
        .disabled(!!this.busy || !room.leaveVersion))
      .child(control("send-report", "Send report", cx => this.run(cx, async () => {
        await reportRoom(room.id, report.reason.value());
        report.sent = true;
      })).disabled(!!this.busy || !report.reason.value().trim()))
      .child(control("cancel-report", "Cancel report", close))
      .when(!!this.error, el => el.child(this.error));
  }
  run(cx, action) {
    if (this.busy) return;
    const scope = this.panelScope;
    this.busy = true; this.error = ""; cx.notify();
    cx.spawn(async cx => {
      try { await action(cx); } catch (err) {
        if (scope === this.panelScope) this.error = String(err);
      }
      this.busy = false; cx.notify();
    });
  }
  render(cx) {
    const people = members();
    const prefs = presentation();
    const t = translator(prefs.language);
    const guest = isGuest();
    const {colors, compact, fontDelta, bigEmoji, showStickersButton, timestamps, layout, imageSize} = prefs;
    const button = (id, text, action) => Button.new(id).accessibility_label(text).cursor_pointer().rounded(6).p(6)
      .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
      .on_click((_, cx) => action(cx)).child(text);
    const root = v_flex().size_full().bg(colors.panel).text_color(colors.text).p(12)
      .border_l(1).border_color(colors.panelDivider).text_size(16 + fontDelta);
    const preview = roomListPage().linkedRoom;
    const id = selectedRoom(), panel = preview ? null : roomPanel();
    if (this.panelScope?.room !== id || this.panelScope?.panel !== panel) {
      if (this.panelScope) this.clearPeopleSearch();
      this.invite = null;
      this.infoCursor = null;
      this.topicCollapsed = false;
      if (panel === "info") this.infoScroll.scroll_to_item(0);
      this.panelScope = {room:id, panel};
      this.error = "";
    }
    if (preview) return root.child("Join the previewed room to view its details.");
    const room = rooms().find(r => r.id === id);
    if (roomPanel() !== "pins") this.pinOptions = this.pinFocus = null;
    if (roomPanel() !== "pins" || this.pinAction?.room !== room?.id || guest) this.pinAction = null;
    if (roomPanel() !== "pins" || this.unpinReview?.room !== room?.id || !room?.canPin || guest) this.unpinReview = null;
    if (guest || room?.id !== this.invite?.roomId) this.invite = null;
    if (panel !== "info" || room?.id !== this.report?.roomId) this.report = null;
    if (this.report?.leaveVersion && room.leaveVersion !== this.report.leaveVersion) {
      this.report.leaveVersion = null;
      this.error = "Membership changed. Review the room again.";
    }
    const previousRoot = this.replyRoot;
    this.replyRoot = null;
    if (panel !== "threads" || !room?.canSendMessages || threadConversation()?.root !== previousRoot) {
      this.composerMenu.form = null;
    }
    if (roomPanel() !== "threads" || threadConversation()?.root !== this.threadOptions) this.threadOptions = null;
    if (roomPanel() !== "threads" || previousRoot || this.filterMenu !== room?.id) this.filterMenu = null;
    if (this.threadMenu && (roomPanel() !== "threads" || threadConversation()?.root !== this.threadMenu.root)) {
      this.threadMenu = null;
    }
    if (guest && (panel === "files" || panel === "extensions")) {
      const files = panel === "files";
      return root.pt(0).gap(8).child(this.panelHeader(prefs, t, t(files ? "Files" : "Extensions")))
        .child(button("guest-login", t(files ? "Sign in to view files" : "Sign in to use extensions"),
          () => openSettings("signIn")))
        .when(accountMenuActions().registration, el => el.child(
          button("guest-register", t(files ? "Create account to view files" : "Create account to use extensions"),
            () => openSettings("register"))));
    }
    if (roomPanel() === "extensions" && room) {
      const widgets = roomWidgets();
      const control = (id, name, text, action) => Button.new(id).accessibility_label(name).justify_start().p(6)
        .focus(el => el.bg(colors.selected)).hover(el => el.bg(colors.field)).cursor_pointer()
        .on_click((_, cx) => action(cx)).child(t(text));
      const scope = this.panelScope;
      const event = openWidgetEvent();
      if (scope.card !== event || scope.canEdit !== widgets?.canEdit) {
        if (scope.card !== event || widgets?.canEdit) this.error = "";
        scope.card = event;
        scope.canEdit = widgets?.canEdit;
        scope.options = scope.removal = null;
      }
      const review = widgets?.canEdit && widgets.items.find(w => w.eventId === scope.removal);
      if (!review) scope.removal = null;
      const cancel = cx => { scope.removal = null; this.widgetTrigger.focus(); cx.notify(); };
      const confirm = el => el.child(widgetRemoval(review, prefs, t, this.widgetCancel, !!this.busy, cancel,
        cx => this.run(cx, () => {
          scope.removal = null;
          return removeRoomWidget(room.id, review.id, review.eventId);
        })));
      const opened = event && widgets?.items.find(widget => widget.eventId === event);
      if (opened) {
        const options = this.widgetOptions(room.id, widgets, opened, prefs, t, true);
        const details = v_flex().id("widget-details").flex_1().min_h(0).overflow_y_scrollbar().pt(16).gap(8)
          .child(h_flex().items_center().gap(12).child(widgetAvatar(opened))
            .child(div().min_w(0).child(opened.origin)))
          .child(div().text_size(13).text_color(colors.muted).child(t("Added or updated by {sender}", opened)))
          .when(opened.canLoad, el => el.child(control("load-widget", t("Load widget") + ": " + opened.name, "Load widget",
            cx => this.run(cx, () => loadRoomWidget(room.id, opened.eventId))).disabled(!!this.busy)))
          .child(control("pin", t("Pin") + " " + opened.name, "Pin", cx => this.run(cx, async () => {
            await setRoomWidgetPinned(room.id, opened.id, true);
            if (selectedRoom() === room.id && roomPanel() === "extensions") showRoomPanel("extensions");
          })).disabled(!!this.busy || widgets.pinned.length >= 3))
          .when(hasWidgetPanel(), el => el.child(control("maximise", t("Maximise") + " " + opened.name, "Maximise",
            cx => this.run(cx, () => maximiseRoomWidget(room.id, opened.id))).disabled(!!this.busy)))
          .when(!!this.error, el => el.child(this.error));
        return root.pt(0).child(this.panelHeader(prefs, t, opened.name, options, "extensions"))
          .child(details).when(!!review, confirm);
      }
      const empty = !widgets?.items.length;
      const add = t("Add extensions");
      return root.pt(0).pb(0).when(empty, el => this.emptyBackground(el, prefs))
        .child(this.panelHeader(prefs, t, t("Extensions")))
        .child(v_flex().id("widget-list").flex_1().min_h(0).overflow_y_scrollbar().mt(24).ml(-12).mr(-2).px(16)
          .child(Button.new("add-extensions").accessibility_label(add).cursor_pointer().flex_none().h(36).w_full()
            .items_center().justify_center().gap(8).rounded(18).border(1).border_color(colors.buttonBorder)
            .font_semibold().text_size(15 + fontDelta).bg(colors.panel)
            .hover(el => el.bg(colors.field)).focus(el => el.border_color(colors.accent))
            .on_click(() => openIntegrationManager(room.id))
            .child(svg("shipped/icons/add.svg").w(20).h(20)).child(add))
          .when(empty, el => el.pb(78).child(div().flex_1())
            .child(this.emptyPanel(prefs, "extensions", t("Boost productivity with more tools, widgets and bots"),
              t("Select “{action}” to browse and add extensions to this room", {action:add})).mx(12))
            .child(div().flex_1()))
          .when(!empty, el => el.child(div().flex_none().my(24).h(1).bg(colors.panelDivider)))
          .children((widgets?.items || []).map(widget => {
            const pinned = widgets.pinned.includes(widget.id);
            const maximised = widgets.maximised === widget.id;
            const pinAction = maximised ? "Unmaximise" : pinned ? "Unpin" : "Pin";
            const full = !pinned && widgets.pinned.length >= 3;
            const {id, name, eventId} = widget;
            const pinLabel = `${t(pinAction)} ${name} ${id}` + (full ? ": " + t("Unpin another widget first").toLowerCase() : "");
            const pin = Button.new("pin-" + id).accessibility_label(pinLabel).w(24).h(40).flex_none()
              .cursor_pointer().items_center().justify_center().text_color(colors.secondaryIcon)
              .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
              .child(svg("shipped/icons/pin-solid.svg").w(16).h(16));
            return h_flex().id(eventId).flex_none().items_center().pr(8).rounded(8).hover(el => el.bg(colors.field))
              .child(Button.new("open-" + id).accessibility_label(t("Open {name} {id}", widget)).flex_1().min_w(0).min_h(40)
                .pl(12).pr(4).py(8).gap(12).items_center().justify_start().disabled(pinned || maximised)
                .focus(el => el.bg(colors.selected)).when(!pinned && !maximised, el => el.cursor_pointer())
                .tooltip(pinned ? t("Unpin to view in the right panel") : maximised ? t("Minimise to view in the right panel") : widget.origin)
                .on_click((_, cx) => this.run(cx, () => openRoomWidget(room.id, eventId)))
                .child(widgetAvatar(widget))
                .child(div().min_w(0).font_medium().text_size(15 + fontDelta).line_clamp(2).text_ellipsis().child(name)))
              .when(widgets.canEdit, row => row.child(this.widgetOptions(room.id, widgets, widget, prefs, t)))
              .child(pin.tooltip(t(full ? "Unpin another widget first" : pinAction))
                .disabled(!!this.busy || full).when(pinned, el => el.text_color(colors.accent))
                .on_click((_, cx) => this.run(cx, () => setRoomWidgetPinned(room.id, id, !pinned))));
          }))
          .when(widgets?.canPublishLayout, el => el.child(control("publish-layout", t("Set layout for everyone"), "Set layout for everyone",
            cx => this.run(cx, () => publishRoomWidgetLayout(room.id))).disabled(!!this.busy).p(4).mt(40).underline().text_size(15 + fontDelta))))
        .when(!!review, confirm)
        .when(!!this.error, el => el.child(this.error));
    }
    if (roomPanel() === "files") {
      root.pt(0).gap(8).child(this.panelHeader(prefs, t, t("Files")));
      if (!room) return root.child(t("You must join the room to see its files"));
      const {items, atStart} = roomFiles();
      // Check one older page before calling the gallery empty. A room can
      // have many years of text, so leave further pages to the user.
      if (!items.length && !atStart && !this.panelScope.checkedFiles && !this.busy) {
        const scope = this.panelScope;
        scope.checkedFiles = true;
        cx.timer.after(0, cx => {
          if (scope === this.panelScope && selectedRoom() === room.id && roomPanel() === "files")
            this.run(cx, () => loadEarlierFiles(room.id));
        });
        return root.child(t("Working…"));
      }
      if (!items.length && this.busy) return root.child(t("Working…"));
      return root.when(!items.length, el => this.emptyBackground(el, prefs))
        // Element centres the empty state inside the file timeline's content
        // column. Leave room for its end gutter and the history control.
        .when(!items.length, el => el.child(v_flex().id("files-empty").flex_1().min_h(0)
          .overflow_y_scrollbar().items_center().pr(40).pb(atStart ? 100 : 64).child(div().flex_1())
          .child(this.emptyPanel(prefs, "files", t("No files visible in this room"),
            t("Attach files from chat or just drag and drop them anywhere in a room.")).w(215).max_w_full())
          .child(div().flex_1())))
        .when(!!items.length, el => el.child(list("files-" + room.id, items.length, i => items[i].eventId, i =>
          v_flex().px(4).pt(i ? 24 : 8).pb(i + 1 === items.length ? 16 : 0)
            .when(i > 0, tile => tile.child(div().flex_none().h(1).mb(24).bg(colors.panelDivider)))
            .child(this.fileTile(room, items[i], prefs, t)))
          .flex_1().min_h(0).on_item_click((key, cx) => {
            if (selectedRoom() !== room.id || roomPanel() !== "files") return;
            if (seekWithArrow(room.id, key)) return;
            if (key.startsWith("open-image:")) return openImage(room.id, key.slice(11));
            const id = key.slice(key.indexOf(":") + 1);
            const row = items.find(r => r.id === id);
            if (!row) return;
            if (key.startsWith("time:")) this.run(cx, () => openTimelineEvent(room.id, row.eventId));
            else this.attachmentAction(room, row, key, cx);
          })))
        .when(!atStart, el => el.child(button("earlier-files", t("Load earlier files"), cx =>
          this.run(cx, () => loadEarlierFiles(room.id))).disabled(!!this.busy)))
        .when(this.busy || !!this.error, el => el.child(this.error || t("Working…")));
    }
    if (roomPanel() === "threads") {
      const registration = guest && accountMenuActions().registration;
      if (guest) return root.gap(8)
        .child(div().font_semibold().child("Threads"))
        .child(div().child(registration ? "Sign in or create an account to view threads." : "Sign in to view threads."))
        .child(button("guest-thread-login", "Sign in to view threads", () => openSettings("signIn")))
        .when(registration, el => el.child(button("guest-thread-register", "Create account to view threads", () => openSettings("register"))))
        .child(button("close", "Close", () => closeRoomPanel()));
      const thread = threadConversation();
      if (thread) {
        const unencrypted = room.access.encrypted === false;
        this.reply.set_placeholder(t(unencrypted ? "Reply to unencrypted thread…" : "Reply to thread…"));
        if (previousRoot !== thread.root || this.replyRoom !== room.id) {
          this.reactionPicker.close();
          this.spoilers = new Spoilers();
          this.expandedReactions = new Set();
          this.linkPreviews = new LinkPreviews();
          this.hoveredReply = this.focusedReply = this.highlightReply = this.revealReply = null;
          this.threadTargetRevision = null;
          this.readers.close();
        }
        const revealEnd = previousRoot === thread.root && this.replyRoom === room.id && thread.sendRevision !== this.sendRevision;
        this.sendRevision = thread.sendRevision;
        const positions = draftRoomMentions(thread.root);
        this.mentions.syncDraft(thread.draft, positions, previousRoot !== thread.root || this.replyRoom !== room.id, cx);
        this.replyRoot = thread.root; this.replyRoom = room.id;
        const rows = thread.rows.filter(row => row.sender);
        if (thread.target && thread.targetRevision !== this.threadTargetRevision) {
          const target = rows.find(row => row.eventId === thread.target);
          if (target) {
            this.highlightReply = this.revealReply = target.id;
            this.threadTargetRevision = thread.targetRevision;
          }
        }
        const seeking = thread.target && thread.targetRevision !== this.threadTargetRevision;
        const modern = layout === "group";
        const pictureSize = modern ? compact ? 22 : 32 : 20;
        const bodySize = 15 + fontDelta;
        const lineHeight = Math.round(22 * bodySize / 15);
        const clockSize = Math.max(9, Math.round(10 * (16 + fontDelta) / 16));
        const sideClock = modern && clockSize * (prefs.twelveHour ? 4.4 : 3) <= 48;
        const toolRow = this.threadMenu?.anchor ? this.threadMenu.key : this.toolFocus.target(this.hoveredReply, this.focusedReply);
        const reveal = this.revealReply ? rows.findIndex(row => row.id === this.revealReply) : -1;
        const scrollTo = this.threadEdge === "first" ? 0 : this.threadEdge === "last" || revealEnd ? rows.length : reveal >= 0 ? reveal : null;
        this.threadEdge = this.revealReply = null;
        const edit = messageEditDraft(thread.root);
        const menuRow = takeMessageMenuRequest(room.id, thread.root);
        if (menuRow) this.threadMenu = {root:thread.root, key:menuRow};
        if (this.threadMenu?.prompt === "Edit" && this.threadMenu.key !== edit?.rowId) {
          this.threadMenu = null;
        }
        const focusEdit = edit?.rowId && takeMessageEditFocus(room.id, edit.eventId, thread.root);
        if (edit?.rowId && (focusEdit || !this.threadMenu)) {
          this.threadMenu = {root:thread.root, key:edit.rowId, prompt:"Edit", eventId:edit.eventId, input:this.editReply};
          this.editMentions.openEdit(edit.eventId, edit.text, edit.roomMentions, thread.root);
          if (focusEdit) this.editReply.focus();
        } else if (edit?.rowId && this.threadMenu?.prompt === "Edit") {
          this.editMentions.refreshEdit(edit);
        }
        if (this.threadMenu?.reacting && !room.canReact) this.threadMenu = null;
        if (!room.canPin && (this.threadMenu?.prompt === "Pin" || this.threadMenu?.prompt === "Unpin")) this.threadMenu = null;
        if (this.threadMenu?.prompt === "Vote" && !room.canVote) this.threadMenu = null;
        const picker = this.reactionPicker.target && this.reactionPicker.render(
          rows.find(row => row.id === this.reactionPicker.target), room, colors);
        let target = this.threadMenu && rows.find(row => row.id === this.threadMenu.key);
        if (this.threadMenu?.anchor && (target?.eventId !== this.threadMenu.eventId ||
            !messageActions(target, room, true).includes("Options"))) this.threadMenu = target = null;
        const member = id => people.find(m => m.id === id);
        const receiptFor = messageReceipts(rows.length, i => rows[i], member, prefs, t, this.readers);
        const readers = prefs.showReadReceipts && !target && !picker && this.readers.row
          && rows.find(row => row.id === this.readers.row && !row.hiddenByPolicy && row.readReceipts.length);
        if (!readers) this.readers.close();
        const selection = this.threadMenu?.selection;
        const pinAction = (target?.message || target?.poll) && target.eventId && !target.hiddenByPolicy && room.canPin
          ? room.pinnedEvents.includes(target.eventId) ? "Unpin" : "Pin"
          : null;
        const prompt = this.threadMenu?.prompt;
        const promptInput = this.threadMenu?.input;
        const moveEdit = (direction, cx) => {
          const result = editKey(this.editReply, room.id, thread.root, target.eventId, direction, cx);
          if (result === "composer") {
            this.threadMenu = null;
            this.reply.focus();
          } else if (result === "edit") {
            const next = messageEditDraft(thread.root);
            this.threadMenu = {root:thread.root, key:next.rowId, prompt:"Edit", eventId:next.eventId, input:this.editReply};
            takeMessageEditFocus(room.id, next.eventId, thread.root);
            this.editMentions.openEdit(next.eventId, next.text, next.roomMentions, thread.root);
            this.editReply.focus();
          }
        };
        const mayRemove = target?.own ? room.canRedactOwn : room.canRedactOthers;
        const promptFor = (target, label, text, cx) => {
            if (label === "Edit" && messageEditDraft(thread.root)) {
              this.threadMenu = null; cx.notify(); return;
            }
            this.threadMenu.prompt = label;
            if (label === "Reply") {
              this.threadMenu.input = this.directReply;
              this.directReply.set_placeholder(t(unencrypted ? "Send an unencrypted reply…" : "Send a reply…"));
              this.directReply.set_value("");
              this.directReply.focus();
             } else if (label === "Edit") {
               this.threadMenu.eventId = target.eventId;
               text = target.editBody ?? text;
              setMessageEditDraft(room.id, target.eventId, text, thread.root, target.roomMentions);
              this.threadMenu.input = this.editReply;
              this.editMentions.openEdit(target.eventId, text, target.roomMentions, thread.root);
              this.editReply.focus();
            } else if (text !== undefined) {
              const placeholder = label === "Remove" ? "Optional reason" : label === "Report" ? "Reason for reporting" : "Enter text…";
              this.threadMenu.input = TextareaState.new({value:text, rows:2, placeholder});
              this.threadMenu.input.on("change", (_, cx) => cx.notify());
              this.threadMenu.input.focus();
            }
            cx.notify();
        };
        const options = this.threadMenu?.anchor && this.toolFocus.options(
          this.threadMenu.anchor, target, room, thread.root, prefs, t, {
            close: (cx, restore) => {
              if (restore) this.focusedReply = target.id;
              this.threadMenu = null;
              cx.notify();
            },
            run: (cx, action) => this.run(cx, action),
            prompt: (name, cx) => {
              this.threadMenu = {root:thread.root, key:target.id};
              promptFor(target, name, name === "End poll" ? undefined : "", cx);
            },
          });
        const openPrompt = (label, text) => Button.new("thread-" + label).accessibility_label(label)
          .p(6).cursor_pointer().child(label).on_click((_, cx) => promptFor(target, label, text, cx));
        const menuAction = (label, action, accessible = label) => Button.new("thread-" + label).accessibility_label(accessible)
          .disabled(!!this.busy)
          .cursor_pointer().p(6).child(label).on_click((_, cx) => {
            const menu = this.threadMenu;
            this.run(cx, async cx => {
              await action(cx);
              if (this.threadMenu === menu) this.threadMenu = null;
            });
          });
        const file = attachment(room.id, thread.root), draftPreview = file && thumbnail(file.id);
        const choose = cx => this.run(cx, () => chooseAttachment(room.id, thread.root));
        return root.id("thread-conversation").pt(0).gap(8).key_context("ChatrixThread")
          .on_size_change(({width}, cx) => this.composerMenu.measure(width, 400, cx))
          .when(room.canSendMessages && !this.mentions.recovery, el => el.on_action("attach-thread-file", (_, cx) => choose(cx))
            .on_action("focus-chat", () => { if (!this.threadMenu) this.reply.focus(); })
            .when(prefs.markdown, el => this.formatting.bind(el))
            .when(showStickersButton, el => el.on_action("thread-stickers", () => openStickerPicker(room.id, thread.root))))
          .on_action("first-message", (_, cx) => { this.threadEdge = "first"; cx.notify(); })
          .on_action("page-up", (_, cx) => { this.threadPage = (this.threadPage ?? 0) - 1; cx.notify(); })
          .on_action("page-down", (_, cx) => { this.threadPage = (this.threadPage ?? 0) + 1; cx.notify(); })
          .on_action("latest-message", (_, cx) => { this.threadEdge = "last"; cx.notify(); })
        .child(this.panelHeader(prefs, t, t("Thread"), this.threadActions(room.id, thread.root, prefs, t), "threads"))
        .when(!thread.atStart, el => el.child(button("earlier", "Earlier replies", cx =>
          this.run(cx, () => loadEarlierReplies(room.id, thread.root)))))
        .child(list("thread-" + thread.root, rows.length, i => rows[i].id, i => {
           const row = rows[i], name = contactLabel(row.sender) || row.name || row.sender;
           // Keep a date divider with its message so selections and receipts
           // still use reply indices.
           const day = row.timestamp != null && formatTimestamp(row.timestamp);
           const previous = rows[i - 1];
           const newDay = day && (previous?.timestamp == null || formatTimestamp(previous.timestamp)?.date !== day.date);
           const grouped = modern && !newDay && continuesMessage(row, previous, true);
           const hovered = this.hoveredReply === row.id || this.hoveredReply === "tools:" + row.id;
           const showTime = timestamps || layout === "irc" || i === rows.length - 1
             || hovered || this.focusedReply === row.id || target?.id === row.id;
           const tools = toolRow === row.id
             && (row.message || row.poll) && (row.eventId || row.status) && !row.hiddenByPolicy && (!this.threadMenu || !!options) && !picker;
           const clock = showTime && eventClock(row, sideClock ? clockSize : 12 + fontDelta, colors, t);
           const receipt = receiptFor(row, !!target || !!picker);
           const size = row.emojiOnly && bigEmoji ? 48 : bodySize;
           const footer = messageFooter(row, room, prefs, t, member, this.expandedReactions, this.reactionPicker.target === row.id);
           const large = imageSize === "large", media = large ? row.largeImage : row.image;
            const preview = (media || row.attachment?.video) && !row.hiddenByPolicy && mediaPreviewVisible(room.id, row.sender, row.eventId || "") && timelinePicture(room.id, row, large, prefs);
           const message = v_flex().id(row.id).text_size(bodySize)
            .when(grouped, el => this.toolFocus.continuation(el, row, timestamps || i === rows.length - 1, t))
            .when(modern, el => el.pl(56).pr(4).pt(grouped ? 0 : compact ? 6 : 16))
            .when(!modern, el => el.gap(2).py(3))
            .when(this.highlightReply === row.id, el => el.bg(colors.selected))
            .when(!grouped || clock && !sideClock, el => el.child(h_flex().items_center().gap(6)
              .when(modern, line => line.ml(-48).gap(48 - pictureSize))
              .when(!grouped, line => line.child(senderAvatar(row, name, pictureSize, colors, t))
                .child(senderName(row, name, fontDelta)))
              .when(clock && !sideClock, line => line.child(clock))))
            .child(h_flex().items_end()
              .when(modern && !!tools && this.highlightReply !== row.id,
                el => el.ml(-56).pl(56).rounded(8).bg(colors.eventCard))
              .child(v_flex().relative().min_w(0).flex_1()
              .when(clock && sideClock, el => el.child(h_flex().absolute().left(-56).top(2).w(48)
                .h(lineHeight).items_center().justify_center().child(clock)))
                .when(!!preview, el => el.child(preview))
              .when(!row.poll && (!row.sticker || !preview), el => el.child(h_flex().gap(4).items_start().py(2)
                .when(row.edited, line => line.items_end())
                .when(row.highlighted, el => el.bg(colors.messageHighlight).rounded(4))
                .when(row.emote, el => el.child("* " + name))
                .child(row.verificationRecipient ? verificationCard(row, name, prefs, t) :
                  row.formattedBody ? this.spoilers.render("reply-" + row.id, row.formattedBody, size, prefs) :
                  plainMessage("reply-" + row.id, row.body, i, colors).text_size(size)
                    .when(size !== 48, text => text.line_height(`${lineHeight}px`)))
                .when(row.edited, line => line.child(editedMarker(row, prefs, t)))))
              .when(row.hiddenByPolicy && !!row.eventId, el => el.cursor_pointer().child(div().text_color(colors.accent).child("Reveal message")))
              .when(row.hasPreviewLinks && !!row.eventId, el => el.child(this.linkPreviews.render(room.id, row, thread.root, colors)))
               .when(!row.hiddenByPolicy && row.attachment?.audio && !!row.eventId, el => el.child(audioControl(row, room.id, colors)))
               .when(!row.hiddenByPolicy && row.attachment?.video && !!row.eventId, el => el.child(this.video.render(row, colors)))
                .when(!!row.location, el => el.child(mapLink(row, colors)))
                .when(!!row.poll && !row.hiddenByPolicy, el => el.child(pollCard(row, room.canVote, prefs, t)))
             .when(!!footer, el => el.child(footer))
             .when(!!row.status, el => el.child(div().text_size(12).child(row.status))))
              .when(!!receipt, el => el.child(receipt.flex_none().mr(12).mb(1)))
              .when(!!tools, el => el.relative().child(messageTools(row, room, true, prefs, t, this.toolFocus))));
           return v_flex()
             .when(newDay, el => el.child(dateDivider("date-" + row.id, day.dayLabel, colors, fontDelta).min_h(36)))
             .child(message);
        }, {followTail:true, alignBottom:true, scrollTo, page:this.threadPage ?? 0}).ml(-4).flex_1().min_h(0)
          .on_focused_item((key, cx) => {
            if (key && key !== this.focusedReply) this.hoveredReply = null;
            this.focusedReply = key;
            cx.notify();
          })
          .on_item_hover((key, hovered, cx) => {
            if (!hovered && key !== this.hoveredReply) return;
            this.hoveredReply = hovered ? key : null;
            cx.notify();
          })
          .on_item_secondary_click((key, event, cx) => {
            if (this.busy) return;
            this.threadMenu = {root:thread.root, key, selection:event.selection};
            cx.notify();
          })
              .on_item_click((key, cx, bounds) => {
                if (key.startsWith("https://matrix.to/#/") || key.startsWith("matrix:")) {
                  this.run(cx, () => openMatrixLink(key));
                  return;
                }
                 if (seekWithArrow(room.id, key)) return;
                 if (key.startsWith("vote:")) {
                   if (!this.threadMenu && this.replyRoot === thread.root && selectedRoom() === room.id)
                     this.run(cx, () => activatePollVote(room, key, id => rows.find(r => r.id === id)));
                   return;
                 }
                 if (this.toolFocus.move(key, cx)) return;
                 if (key.startsWith("message-tool:")) {
                   if (this.busy || this.threadMenu || this.replyRoot !== thread.root || selectedRoom() !== room.id) return;
                   const [id, name] = JSON.parse(key.slice("message-tool:".length));
                   const row = rows.find(row => row.id === id);
                   if (!messageActions(row, room, true).includes(name)) return;
                   this.hoveredReply = null;
                   const action = immediateAction(row, room.id, name);
                   if (action) return this.run(cx, action);
                   this.threadMenu = {root:thread.root, key:id};
                   if (name === "Options") {
                     this.threadMenu.eventId = row.eventId;
                     this.threadMenu.anchor = this.toolFocus.openOptions(bounds, cx);
                   } else promptFor(row, name, name === "Edit" ? row.body : undefined, cx);
                   return;
                 }
                 if (key.startsWith("add-reaction:") || key.startsWith("tool-react:")) {
                   if (this.busy || this.replyRoot !== thread.root || selectedRoom() !== room.id
                       || this.threadMenu && key.startsWith("tool-react:")) return;
                   this.hoveredReply = null;
                   this.toolFocus.openReaction(key, bounds, cx, this.reactionPicker, (row, emoji, cx) => {
                     this.run(cx, () => toggleReaction(room.id, row, emoji));
                     this.reply.focus();
                   }, id => { this.focusedReply = id; });
                   return;
                 }
                 if (key.startsWith("show-reactions:")) {
                   this.expandedReactions.add(key.slice("show-reactions:".length));
                   cx.notify();
                   return;
                 }
                 if (key.startsWith("reaction:")) { this.run(cx, () => activateReaction(room.id, key)); return; }
                 if (key.startsWith("time:")) {
                   this.highlightReply = this.revealReply = key.slice(5);
                   cx.notify();
                   return;
                 }
                 if (key.startsWith("edits:")) {
                   if (this.replyRoot !== thread.root || selectedRoom() !== room.id || target || picker) return;
                   this.readers.close();
                   openMessageEdits(room.id, key.slice(6));
                   return;
                 }
                 if (key.startsWith("readers:")) {
                   if (!target && !picker && prefs.showReadReceipts) this.readers.open(key.slice(8), bounds, cx);
                   return;
                 }
                 if (key.startsWith("sender:")) { this.run(cx, () => openProfile(key.slice(7))); return; }
               if (key.startsWith("open-image:")) { openImage(room.id, key.slice(11), thread.root); return; }
              if (this.spoilers.toggle(key, cx) || this.linkPreviews.toggle(key, cx, room.id, thread.root)) return;
             const row = rows.find(r => r.id === key);
             if (row?.hiddenByPolicy && row.eventId) this.run(cx, () => revealPolicyMessage(room.id, row.eventId));
              else if (row?.attachment?.audio && row.eventId) toggleAudio(room.id, row.eventId);
               else if (row?.attachment?.video && row.eventId) this.video.open(cx, room.id, row.eventId);
               else if (row?.poll && !row.poll.ended && row.eventId && room.canVote && !this.busy) {
                 this.threadMenu = {root:thread.root, key, prompt:"Vote", choices:new Set(row.poll.answers.filter(a => a.selected).map(a => a.id))};
                 cx.notify();
               }
          })
          .when(!seeking && connection() === "online" && !prefs.lowBandwidth, el => el.on_last_visible_item((key, cx) => {
            const event = rows.find(r => r.id === key)?.eventId;
            if (event && event !== thread.root && this.replyRoot === thread.root && selectedRoom() === room.id) {
              cx.spawn(async () => { await readThrough(room.id, event, thread.root); });
            }
          })))
          .when(!!readers, el => el.child(this.readers.render(readers, member, prefs, t)))
          .when(prompt === "Reported", el => el.child("Report sent to the homeserver")
            .child(menuAction("Done", () => {})))
          .when(!!target && !!prompt && prompt !== "Reported", el => el.child(v_flex().gap(4)
             .when(prompt === "Edit" || prompt === "Reply", bar => bar.key_context("ChatrixThreadEdit").on_action("cancel-thread-edit", (_, cx) => {
              if (this.busy) return;
              if (prompt === "Edit") setMessageEditDraft(room.id, target.eventId, null, thread.root);
              this.threadMenu = null; this.reply.focus(); cx.notify();
             }))
             .when(prompt === "Edit" && room.canSendMessages && !this.busy, bar => bar
               .on_action("edit-previous", (_, cx) => moveEdit("previous", cx))
               .on_action("edit-next", (_, cx) => moveEdit("next", cx)))
            .when(prompt === "Report", bar => bar.child("Reason for reporting this message")
              .when(!!reportNotice(), d => d.child(TextView.html("thread-report-notice", reportNotice()).scrollable(false).text_color(colors.text)))
              .child(Button.new("ignore-reported").accessibility_label("Ignore sender: " + (this.threadMenu.ignore ? "on" : "off"))
                .p(6).cursor_pointer().on_click((_, cx) => { this.threadMenu.ignore = !this.threadMenu.ignore; cx.notify(); })
                .child(this.threadMenu.ignore ? "✓ Ignore sender" : "Ignore sender")))
             .when(prompt === "Vote" && !!target.poll, bar => {
               const menu = this.threadMenu;
               return bar.child(voteChoices(target.poll, menu.choices, (label, action) =>
                 Button.new("thread-vote-" + label).accessibility_label(label).disabled(!!this.busy)
                   .p(5).cursor_pointer().child(label).on_click((_, cx) => action(cx)),
                 cx => this.run(cx, async () => {
                   await voteInPoll(room.id, target.id, [...menu.choices]);
                   if (this.threadMenu === menu) this.threadMenu = null;
                 })));
             })
             .when(prompt === "End poll" && !!target.poll, bar => bar.child("Ending this poll reveals the final results and closes voting.")
               .child(menuAction("Confirm End poll", () => endPoll(room.id, target.id))))
            .when(prompt === "Reply", bar => bar.child(h_flex().items_center().gap(6)
              .when(unencrypted, box => box.child(encryptionWarning("unencrypted-thread-reply", colors, t)))
              .child(div().min_w(0).truncate().child(messageSummary(target)))))
             .when(!!promptInput, bar => {
               const field = Textarea.new(promptInput).w_full().h(64).px(6).bg(colors.field)
                 .disabled((prompt === "Reply" || prompt === "Edit") && !room.canSendMessages);
               const completion = prompt === "Edit" ? this.editMentions : prompt === "Reply" ? this.directMentions : null;
               return bar.child(completion ? completion.editor(field, colors, room.canSendMessages, thread.root, cx).h(64).flex_none() : field);
             })
            .when(prompt === "Reply" && room.canSendMessages, bar => bar.child(button("confirm-reply", "Confirm Reply",
              cx => this.sendDirectReply(cx)).disabled(!!this.busy)))
            .when(prompt === pinAction, bar => bar.child(menuAction("Confirm " + pinAction,
              () => setMessagePinned(room.id, target.eventId, pinAction === "Pin"))))
            .when(prompt === "Edit" && !this.editMentions.recovery && target.editable && room.canSendMessages, bar => bar.child(button("confirm-edit", "Confirm Edit",
              cx => this.saveEdit(cx)).disabled(!!this.busy)))
            .when(prompt === "Remove" && mayRemove, bar => bar.child(menuAction("Confirm Remove",
              () => redactMessage(room.id, target.id, promptInput.value()))))
            .when(prompt === "Cancel send", bar => bar.child(menuAction("Confirm cancel send",
              () => cancelMessage(room.id, target.id))))
            .when(prompt === "Report", bar => bar.child(Button.new("report-reply").accessibility_label("Confirm Report")
              .disabled(!!this.busy || !promptInput.value().trim()).p(6).cursor_pointer().child("Confirm Report")
              .on_click((_, cx) => {
                const menu = this.threadMenu;
                this.run(cx, async () => {
                  await reportMessage(room.id, target.id, promptInput.value());
                  menu.prompt = "Reported";
                  if (menu.ignore) await setIgnored(target.sender, true);
                });
              })))
             .child(menuAction(prompt === "Cancel send" ? "Keep message" : "Cancel", () => {
               if (prompt === "Edit") setMessageEditDraft(room.id, target.eventId, null, thread.root);
             },
              prompt === "Cancel send" ? "Keep pending message" : prompt === pinAction ? "Cancel thread pin change" : "Cancel thread " + prompt))))
           .when(edit && !edit.rowId, el => el.child("Unfinished edit to an earlier reply")
             .child(menuAction(t("Copy full edit"), cx => cx.write_to_clipboard(edit.text)))
             .child(menuAction("Discard edit", () => setMessageEditDraft(room.id, edit.eventId, null, thread.root))))
           .when(!!target && this.threadMenu.reacting, el => el.child(v_flex().gap(4)
            .child(this.reactions.render(colors, target.ownReactions, room.canRedactOwn))
            .child(menuAction("Cancel", () => {}, "Close thread reactions"))))
            .when(!!options, el => el.child(options))
            .when(!!target && !options && !prompt && !this.threadMenu.reacting, el => el.child(h_flex().flex_wrap().gap(4)
             .when(target.failedReactionCount > 0, bar => bar.child(menuAction(`Resend ${target.failedReactionCount} reaction(s)`,
               () => retryReactions(room.id, target.id))))
            .when(!target.eventId && target.status.startsWith("Failed:"), bar => bar.child(menuAction("Retry",
              () => retryMessage(room.id, target.id))))
            .when(!target.eventId && !!target.status, bar => bar.child(openPrompt("Cancel send")))
            .when(!!selection?.text, bar => bar.child(menuAction("Copy", cx => cx.write_to_clipboard(selection.text), "Copy thread selection")))
             .when(room.canSendMessages && !this.mentions.recovery && selection?.row != null && rows[selection.row]?.message && !!selection.text.trim(), bar =>
              bar.child(menuAction("Quote", () => {
                this.reply.replace(quotedSelection(selection.text)); this.reply.focus();
              }, "Quote thread selection")))
            .when(!!target.eventId && !target.hiddenByPolicy, bar => bar
              .when(target.message && room.canSendMessages, b => b.child(openPrompt("Reply")))
              .when(target.message && room.canReact, b => b.child(Button.new("thread-react").accessibility_label("React")
                .p(6).cursor_pointer().child("React").on_click((_, cx) => {
                  this.threadMenu.reacting = true;
                  this.reactions.start(cx);
                  cx.notify();
                })))
              .when(!!pinAction, b => b.child(openPrompt(pinAction)))
              .when(target.eventId === thread.root && (!hasWidgetPanel() || !roomWidgets()?.maximised),
                b => b.child(menuAction(t("View in room"), () => openTimelineEvent(room.id, thread.root))))
              .when(target.hasPreviewLinks && !!linkPreviews(room.id, target.eventId, false, thread.root)?.hidden,
                b => b.child(menuAction("Unhide preview", () => setLinkPreviewsHidden(room.id, target.eventId, false, thread.root))))
              .when(target.message && !target.verificationRecipient, b => b.child(menuAction("Forward", () => openForward(room.id, target.id))))
               .when(!!target.attachment || target.sticker && !!target.largeImage, b => b.child(menuAction("Download",
                () => downloadAttachment(room.id, target.eventId))))
              .when(!!target.image || target.attachment?.video, b => {
                const visible = mediaPreviewVisible(room.id, target.sender, target.eventId);
                return b.child(menuAction(visible ? "Hide preview" : "Show preview",
                  () => setMediaPreview(room.id, target.id, !visible)))
                  .when(mediaPreviewOverride(target.eventId) !== null, bar => bar.child(menuAction("Use room setting",
                    () => setMediaPreview(room.id, target.id))));
              })
               .when(target.editable && room.canSendMessages, b => b.child(openPrompt("Edit", target.body)))
               .when(target.poll && !target.poll.ended && mayRemove, b => b.child(openPrompt("End poll")))
              .when(!target.own, b => b.child(openPrompt("Report", "")))
              .when((target.message || target.poll) && mayRemove, b => b.child(openPrompt("Remove", "")))
              .child(menuAction("Copy link", async cx => cx.write_to_clipboard(await messageLink(room.id, target.id))))
              .child(menuAction("Share", () => openMessageShare(room.id, target.id)))
              .when(!!target.externalUrl, b => b.child(menuAction("Source URL", cx => cx.open_url(target.externalUrl))))
              .when(!!target.location, b => b.child(menuAction("Open in OpenStreetMap", cx => cx.open_url(mapUrl(target.location)))))
              .child(menuAction("View source", () => openMessageSource(room.id, target.id)))
              .when(!!target.relatedEvent && presentation().developerMode, b =>
                b.child(menuAction("View related event", () => openTimelineEvent(room.id, target.relatedEvent)))))
            .child(menuAction("Cancel", () => {}, "Close thread selection menu"))))
          .when(room.canSendMessages && !!file, el => el.child(h_flex().items_center().gap(4)
            .when(!!draftPreview, d => d.child(image(draftPreview).w(26).h(26)))
            .child(div().flex_1().truncate().child(file.name))
            .child(button("discard-thread-file", "Remove", () => {
              if (!this.busy) discardAttachment(room.id, file.id, thread.root);
            }))))
          .when(room.canSendMessages && !file && !this.mentions.recovery, el => el.child(this.replyPreview.render(cx, room.id, thread.root, thread.draft, colors)))
          .child(!room.canSendMessages ? postingNotice(this, prefs, t) : composerControls(cx, this, prefs, t, {
            room:room.id, thread:thread.root, input:this.reply, draft:thread.draft, file, unencrypted,
            sendLabel:t("Send"), send:cx => this.sendReply(cx), choose,
          }).ml(-8).mr(-4))
        .when(!!picker, el => el.child(picker))
        .when(!!this.error || !!thread.draftError, el => el.child(this.error || thread.draftError));
      }
      const threads = roomThreads();
      const empty = !threads.loading && !threads.items.length && !threads.more && !threads.error;
      const byId = new Map(people.map(person => [person.id, person]));
      const levels = room?.muted ? {} : threadActivity().find(a => a.room === room?.id)?.roots ?? {};
      // Start at the latest activity. Keep a reader's place when they scroll up.
      const items = threads.items.reverse();
      const newest = items.at(-1)?.root;
      const scroll = this.threadScroll;
      if (newest && (previousRoot || !this.lastThread || this.lastThread !== newest &&
          scroll.offset().y + scroll.viewport_size().height >= scroll.content_size().height - 1)) {
        scroll.scroll_to_item(items.length);
      }
      this.lastThread = newest;
      return root.pt(0).pb(14)
        .when(empty, el => this.emptyBackground(el, prefs))
        .child(this.panelHeader(prefs, t, t("Threads")))
        .when(!!room && (threads.mine || threads.items.length > 0), el => el.child(this.threadControls(room.id, threads.mine, prefs, t)))
        .child(v_flex().id("threads-scroll").flex_1().min_h(0).overflow_y_scrollbar().track_scroll(this.threadScroll)
          .when(!empty, el => el.ml(-4)).gap(12).child(div().flex_1())
          .when(empty, el => el.child(this.emptyPanel(prefs, "threads-outline",
            t("Threads help keep your conversations on-topic and easy to track."),
            t("Use “{action}” when hovering over a message.", {action:t("Reply in thread")}))).child(div().flex_1()))
          .children(items.map(item => this.threadRow(room.id, item, byId, levels[item.root], prefs, t))))
        .when(threads.loading, el => el.child("Loading threads…"))
        .when(!!threads.error, el => el.child(threads.error))
        .when(!!this.error || this.busy, el => el.child(this.error || "Opening thread…"))
        .when(!threads.loading && threads.more, el => el.child(button("more-threads", threads.error ? "Retry" : "More threads", () => loadMoreThreads(room.id))));
    }
    if (roomPanel() === "pins" && room) {
      const pins = pinnedMessages().sort((a, b) => a.timestamp - b.timestamp);
      const count = Math.min(room.pinnedEvents.length, 100);
      const title = count === 0 ? t("Pinned messages") : count === 1 ? t("1 Pinned message") : t("{count} Pinned messages", {count});
      const canUnpin = !guest && room.canPin;
      const target = pins.find(r => r.id === this.pinAction?.id);
      if (!target || target.hiddenByPolicy || (!target.message && !target.poll)
           || !(target.own ? room.canRedactOwn : room.canRedactOthers)) this.pinAction = null;
      const action = this.pinAction;
      const dismiss = cx => { this.pinAction = null; this.pinTrigger.focus(); cx.notify(); };
      const review = this.unpinReview;
      const menu = pins.find(r => r.id === this.pinOptions?.id);
      if (!menu) this.pinOptions = null;
      const cancel = cx => { this.unpinReview = null; this.unpinButton.focus(); cx.notify(); };
      return root.pt(0).pb(0)
        .when(!count, el => this.emptyBackground(el, prefs))
        .child(this.panelHeader(prefs, t, title))
        .when(!pins.length, root => root.child(v_flex().id("pins-empty").flex_1().min_h(0).overflow_y_scrollbar()
          .ml(-12).mr(-2).px(12).pb(14)
          .when(!count, el => el.child(div().flex_1()).child(this.emptyPanel(prefs, "pin",
            t("Pin important messages so that they can be easily discovered"),
            t("Select a message and choose “{action}” to include it here.", {action:t("Pin")}))).child(div().flex_1()))
          .when(count > 0, el => el.child(div().text_color(colors.muted).child(t("Loading pinned messages…"))))))
        .when(!!pins.length, el => el.child(list("pins-" + room.id, pins.length, i => pins[i].id, i =>
          v_flex().px(4).pt(i ? 24 : 16).pb(i + 1 === pins.length ? 16 : 0)
            .when(i > 0, tile => tile.child(div().flex_none().h(1).mb(24).bg(colors.border)))
            .child(this.pinTile(room, pins[i], prefs, t)))
          .flex_1().min_h(0).on_item_click((key, cx, bounds) => {
            if (selectedRoom() !== room.id || roomPanel() !== "pins") return;
            if (seekWithArrow(room.id, key)) return;
            if (key.startsWith("open-image:")) return openImage(room.id, key.slice(11));
            if (key.startsWith("edits:")) {
              if (!menu && !action && !review) openMessageEdits(room.id, key.slice(6));
              return;
            }
            if (key.startsWith("vote:")) {
              this.run(cx, () => activatePollVote(room, key, id => pins.find(r => r.id === id)));
              return;
            }
            const id = key.slice(key.indexOf(":") + 1);
            const row = pins.find(r => r.id === id);
            if (!row) return;
            if (key.startsWith("options:")) {
              this.error = "";
              this.pinFocus = id;
              this.pinOptions = {id, ...bounds};
              this.optionItems[0].focus();
              cx.notify();
            } else if (key.startsWith("thread:")) this.run(cx, () => openTimelineEvent(room.id, row.eventId));
            else if (key.startsWith("reveal:")) this.run(cx, () => revealPolicyMessage(room.id, row.eventId));
            else this.attachmentAction(room, row, key, cx);
          })))
        .when(!!menu, el => el.child(this.pinMenu(room, menu, canUnpin && !review, prefs, t)))
        .when(!!this.error, el => el.child(div().role("status").accessibility_label(this.error)
          .text_size(13 + fontDelta).text_color(colors.critical).child(this.error)))
        .when(!!action, el => el.child(v_flex().flex_none().p(12).gap(8).bg(colors.eventCard)
          .key_context("PinAction").on_action("cancel-pin-action", (_, cx) => dismiss(cx))
          .child(div().font_semibold().child(t("Delete this message?")))
          .child(Textarea.new(action.reason).h(62).px(6).bg(colors.field))
          .child(h_flex().justify_end().gap(8)
            .child(button("cancel-pin-action", t("Cancel"), dismiss).track_focus(this.pinCancel))
            .child(button("delete-pin", t("Delete"), cx =>
              this.run(cx, async () => {
                await redactMessage(room.id, target.id, action.reason.value());
                if (action === this.pinAction) this.pinAction = null;
              })).text_color(colors.critical).disabled(!!this.busy)))))
        .when(canUnpin && !action && !review && count > 0 && pins.length > 0, el => el.child(h_flex().flex_none().h(76).items_center().justify_center()
          .child(button("unpin-all", t("Unpin all messages"), cx => {
            this.error = "";
            this.unpinReview = {room:room.id, ids:room.pinnedEvents};
            this.cancelUnpin.focus();
            cx.notify();
          }).track_focus(this.unpinButton).disabled(!!this.busy))))
        .when(!!review, el => el.child(v_flex().flex_none().gap(12).p(12).bg(colors.eventCard)
          .key_context("UnpinAll").on_action("cancel-unpin-all", (_, cx) => cancel(cx))
          .child(div().font_semibold().child(t("Unpin all messages?")))
          .child(div().text_size(14 + fontDelta).child(t("This removes every pin in the room. You can’t undo this action.")))
          .child(h_flex().justify_end().gap(8)
            .child(button("cancel-unpin-all", t("Cancel"), cancel).track_focus(this.cancelUnpin))
            .child(button("confirm-unpin-all", t("Continue"), cx => {
              this.unpinReview = null;
              this.run(cx, () => unpinAllMessages(room.id, review.ids));
            }).text_color(colors.critical)))));
    }
    if (this.invite) return root.child(this.invite.render(room, colors, cx => { this.invite = null; cx.notify(); }));
    const thirdParty = thirdPartyInvites();
    if (roomPanel() === "info") {
      if (!room) return root.child("No room selected").child(button("close", "Close", () => closeRoomPanel()));
      if (this.report) return root.child(this.reportForm(this.report, room, colors));
      const history = {shared: "New members see history", joined: "New members don't see history",
        invited: "New members don't see history", world_readable: "Anyone can see history"}[room.access.history];
      const historyIcon = {shared:"history", world_readable:"profile"}[room.access.history] || "hide";
      const warning = room.direct && selectedDmTrust() === "untrusted";
      const badge = (label, icon, kind = "info", tint = colors.infoIcon) => h_flex().role("status").accessibility_label(t(label))
        .items_center().gap(4).px(12).py(4).rounded(16).max_w_full()
        .bg(colors[kind + "Badge"]).text_color(colors[kind + "Text"])
        .text_size(13 + fontDelta).line_height(`${20 + fontDelta}px`)
        .child(svg(`shipped/icons/${icon}.svg`).w(16).h(16).flex_none().text_color(tint)).child(t(label));
      const control = (id, name, action) => Button.new(id).cursor_pointer().accessibility_label(name)
        .rounded(6).focus(el => el.bg(colors.selected)).hover(el => el.bg(colors.field))
        .on_click((_, cx) => action(cx));
      const actions = [];
      let group = 0;
      const extensions = !!roomWidgets();
      if ((this.infoCursor === "invite" && !room.canInvite) || (this.infoCursor === "extensions" && !extensions))
        this.infoCursor = null;
      const cursor = this.infoCursor || (guest ? "people" : "favourite");
      const track = (item, id) => {
        if (id === "invite" && !room.canInvite) return item;
        const focus = this.infoFocus[id];
        actions.push({id, focus, group});
        return item.track_focus(focus).tab_stop(id === cursor);
      };
      const move = (event, cx) => {
        if (!["home", "end", "up", "down"].includes(event.keystroke)) return;
        const i = actions.findIndex(a => a.focus.is_focused());
        if (i < 0) return;
        const n = actions.length;
        const next = actions[event.key === "home" ? 0 : event.key === "end" ? n - 1
          : (i + (event.key === "up" ? -1 : 1) + n) % n];
        this.infoCursor = next.id;
        next.focus.focus();
        this.infoScroll.scroll_to_item(next.group);
        cx.stop_propagation(); cx.notify();
      };
      const menuRow = (item, id, name) => track(item, id).mx(-16).px(16).min_h(40).flex_none().gap(12)
        .justify_start().items_center().text_size(15 + fontDelta).font_medium()
        .child(svg(`shipped/icons/${infoIcons[id]}.svg`).w(24).h(24).flex_none())
        .child(div().flex_1().min_w(0).child(name));
      const entry = (id, name, action, trailing) => menuRow(control(id, name, action), id, name)
        .when(trailing !== undefined, el => el.child(div().text_color(colors.muted).text_size(13 + fontDelta).child(String(trailing))));
      const section = () => {
        // The summary is child zero. Reveal the whole group as focus moves.
        group++;
        return v_flex().flex_none().mt(16).pt(16).border_t(1).border_color(colors.panelDivider);
      };
      const picture = avatar(room.avatar, room.name, room.dmPartner || room.id, 80);
      const pictureLabel = t("View room picture: {name}", {name:room.name});
      const collapsed = !!room.topic && this.topicCollapsed;
      const topic = () => {
        const label = t(collapsed ? "Expand room topic" : "Collapse room topic");
        const text = div().flex_1().min_w(0).text_size(13 + fontDelta).text_color(colors.muted)
          .line_height(`${20 + fontDelta}px`);
        if (collapsed) {
          const preview = room.formattedTopic ? messageSpoilers(room.formattedTopic, []).text : room.topic;
          text.line_clamp(2).text_ellipsis().child(preview.replace(/\s+/g, " ").trim());
        } else if (room.formattedTopic) {
          text.child(TextView.html("room-topic-" + room.id, room.formattedTopic).scrollable(false)
            .text_size(13 + fontDelta).text_color(colors.muted));
        } else text.child(room.topic);
        return h_flex().mt(16).w_full().px(12).items_start().child(text)
          .child(panelButton(collapsed ? "chevron-right" : "chevron-down", label, colors,
            cx => { this.topicCollapsed = !collapsed; cx.notify(); }, "toggle-topic").w(24).h(24));
      };
      return root.pt(0).pb(0)
        .child(h_flex().flex_none().mx(-12).px(16).h(64).items_center().gap(12).border_b(1).border_color(colors.panelDivider)
          .child(control("search-messages", t("Search messages…"), () => showRoomSearch(true))
            .flex_1().min_w(0).items_center().justify_start().gap(12).px(12).h(36).rounded(18).border(1)
            .border_color(colors.buttonBorder).text_color(colors.muted).text_size(15 + fontDelta)
            .child(svg("shipped/icons/search.svg").w(18).h(18).flex_none())
            .child(div().min_w(0).truncate().child(t("Search messages…"))))
          .child(panelButton("close", t("Close"), colors, () => closeRoomPanel()).bg(colors.eventCard)))
        .child(v_flex().id("room-info-" + room.id).flex_1().min_h(0).ml(-12).mr(-2).px(16).pb(32).overflow_y_scrollbar()
          .track_scroll(this.infoScroll).on_key_down(move)
          .child(v_flex().flex_none().items_center().pt(20)
            .child(room.avatar ? Button.new("room-info-picture").accessibility_label(pictureLabel).tooltip(pictureLabel)
              .w(80).h(80).rounded(40).cursor_pointer().focus(el => el.border(2).border_color(colors.accent))
              .on_click(() => openRoomAvatar(room.id)).child(picture) : picture)
            .child(div().mt(16).mb(4).max_w_full().text_center().font_semibold().text_size(23 + fontDelta)
              .line_clamp(2).text_ellipsis().tooltip(room.name)
              .line_height(`${32 + fontDelta}px`).child(room.name))
            .when(!!room.canonicalAlias, el => el.child(div().max_w_full().text_center().font_semibold().text_size(13 + fontDelta)
              .line_clamp(2).text_ellipsis().tooltip(room.canonicalAlias).text_color(colors.muted).child(room.canonicalAlias)))
            .child(h_flex().w_full().mt(16).justify_center().flex_wrap().gap(8)
              .when(!room.direct && room.access.join === "public", el => el.child(badge("Public room", "public")))
              .when(room.access.encrypted && !warning, el => el.child(badge("Encrypted", "lock", "success", colors.verifiedIcon)))
              .when(room.access.encrypted === false, el => el.child(badge("Unencrypted", "unencrypted")))
              .when(warning, el => el.child(badge("Untrusted", "alert", "critical", colors.untrustedIcon)))
              .when(!!history, el => el.child(badge(history, historyIcon))))
            .when(!!room.topic, el => el.child(topic()))
            .when(!guest && room.access.canEditTopic && !collapsed, el => {
              const label = t(room.topic ? "Edit topic" : "Add topic");
              return el.child(control("topic", label, () => openRoomSettings(room.id, "topic"))
                .mt(room.topic ? 8 : 16).min_h(22).items_center().text_size(13 + fontDelta).child(div().underline().child(label)));
            }))
          .when(!guest, el => el.child(section()
            .child(menuRow(Toggle.new("favourite").pressed(room.favourite).accessibility_label(t("Favourite"))
              .cursor_pointer().hover(b => b.bg(colors.field)).focus(b => b.bg(colors.selected))
              .on_change((_, cx) => this.run(cx, () => setFavourite(room.id, !room.favourite))), "favourite", t("Favourite"))
              .child(h_flex().w(36).h(20).rounded(10).border(1).p(1).border_color(room.favourite ? colors.brand : colors.listMuted)
                .when(room.favourite, b => b.bg(colors.brand).justify_end())
                .child(div().w(16).h(16).rounded(8).bg(room.favourite ? colors.panel : colors.listMuted))))
            .child(entry("invite", t("Invite"), cx => {
              this.invite = new InviteForm(room.id); cx.notify();
            }).disabled(!room.canInvite).when(!room.canInvite, b => b.text_color(colors.muted)))))
          .child(section().child(entry("people", t("People"), () => showRoomPanel("people")))
            .child(entry("threads", t("Threads"), () => showRoomPanel("threads")))
            .child(entry("pins", t("Pinned messages"), () => showRoomPanel("pins"), Math.min(room.pinnedEvents.length, 100)))
            .child(entry("files", t("Files"), () => showRoomPanel("files")))
            .when(extensions, el => el.child(entry("extensions", t("Extensions"), () => showRoomPanel("extensions")))))
          .child(section().child(h_flex().items_center()
            .child(entry("copy-link", t("Copy link"), cx =>
              this.run(cx, async task => task.write_to_clipboard(await roomLink(room.id)))).mr(0).flex_1())
            .child(track(panelButton("share", t("Share room"), colors, cx => this.run(cx, () => openRoomShare(room.id))), "share")))
            .when(!room.space, el => el.child(entry("polls", t("Polls"), () => openRoomSettings(room.id, "polls"))))
            .child(entry("export-chat", t("Export chat"), () => openRoomExport(room.id)))
            .child(entry("room-settings", t("Room settings"), () => openRoomSettings(room.id))))
          .child(section().child(entry("report-room", t("Report room"), cx => {
              const reason = TextareaState.new({placeholder:"Reason"});
              reason.on("change", (_, cx) => cx.notify());
              this.report = {roomId: room.id, leaveVersion: null, reason, sent:false};
              this.error = ""; cx.notify();
            }).text_color(colors.critical))
            .child(entry("leave-room", t("Leave room"), () => openRoomSettings(room.id, "leave")).text_color(colors.critical)))
          .when(!!this.error, el => el.child(div().text_size(12).child(this.error))));
    }
    const review = thirdParty.find(p => p.eventId === this.thirdPartyEvent);
    if (room && review) {
      const sender = contactLabel(review.sender) || people.find(p => p.id === review.sender)?.name || review.sender;
      const by = t("Invited by {sender}", {sender});
      return root.pt(0).gap(16)
        .child(this.panelHeader(prefs, t, t("Profile"), null, "people"))
        .child(div().font_semibold().text_size(18 + fontDelta).child(review.name))
        .child(div().role("status").accessibility_label(by).child(by))
        .when(!guest && review.canRevoke, el => el.child(div().font_semibold().child(t("Admin tools")))
          .child(button("revoke", t("Revoke invite"), cx =>
            this.run(cx, () => revokeThirdPartyInvite(room.id, review.eventId)))
            .disabled(!!this.busy).text_color(colors.critical)))
        .when(!!this.error, el => el.child(div().text_size(12).child(this.error)));
    }
    this.thirdPartyEvent = null;
    const query = this.search.value().trim().toLowerCase();
    const candidates = new Map(people.map(p => [p.id, p]));
    for (const p of invitedMembers()) candidates.set(p.id, {...p, invited:true});
    for (const invite of thirdParty) candidates.set(invite.eventId, {id:invite.eventId, name:invite.name, invited:true, thirdParty:true});
    // Element includes the separator in its search breakpoint, but not the member count.
    const totalRows = candidates.size + (people.length && candidates.size > people.length ? 1 : 0);
    // Keep room-specific names, pictures and roles when the directory also finds a member.
    for (const p of this.results ?? []) if (!candidates.has(p.id)) candidates.set(p.id, p);
    if (query) for (const id of Object.keys(contacts())) {
      if (!candidates.has(id)) candidates.set(id, {id, name: id});
    }
    const resultIds = new Set((this.results ?? []).map(p => p.id));
    const visible = [...candidates.values()].filter(p => p.thirdParty ? p.name.toLowerCase().includes(query) : resultIds.has(p.id) ||
      [p.id, p.name, contactLabel(p.id) ?? ""].some(value => value.toLowerCase().includes(query)));
    const listId = "members-" + room?.id;
    const cursor = Math.max(0, visible.findIndex(p => p.id === this.focusedMember));
    const move = (index, cx) => {
      if (!visible[index]) return;
      this.focusedMember = visible[index].id;
      this.memberFocus.focus();
      cx.notify();
    };
    return root.pt(0).pb(0)
      .when(panel === "people" && !!room, el => el.child(this.peopleHeader(room, visible.length, totalRows, prefs, t, guest)))
      .when(panel !== "people" || !room, el => el
        .child(div().font_semibold().py(12).child(`${t("Members")} · ${people.length}`))
        .child(Input.new(this.search).w_full().h(32).px(5).bg(colors.field)))
      .child(div().relative().flex_1().min_h(0).mx(-12).key_context("ChatrixPeople")
        .on_action("member-up", (_, cx) => move(cursor - 1, cx))
        .on_action("member-down", (_, cx) => move(cursor + 1, cx))
        .on_action("member-home", (_, cx) => move(0, cx))
        .on_action("member-end", (_, cx) => move(visible.length - 1, cx))
        .child(div().size_full().pr(10).child(list(listId, visible.length, i => visible[i].id, i => {
          const p = visible[i], name = p.thirdParty ? p.name : contactLabel(p.id) || p.name || p.id;
          const row = Button.new(p.id).item_action(p.id)
            .accessibility_label(t(p.thirdParty ? "View invitation: {name}" : "View member profile: {name}", {name}))
            .tab_stop(i === cursor).when(i === cursor, el => el.track_focus(this.memberFocus))
            .w_full().min_h(56).pl(16).pr(12).items_center().justify_start().gap(8)
            .border_b(1).border_color(colors.rowDivider).cursor_pointer()
            .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
            .child(memberAvatar(p, name, colors, t).id("picture").tooltip(p.thirdParty ? name : p.id))
            .child(div().flex_1().min_w(0).truncate().font_medium().text_size(15 + fontDelta).child(name))
            .when(p.invited || !!p.role, el => {
              const role = t(p.invited ? "Invited" : {owner:"Owner", admin:"Admin", moderator:"Moderator"}[p.role]);
              return el.child(div().flex_none().role("status").accessibility_label(`${name}: ${role}`)
                .text_color(colors.muted).text_size(13 + fontDelta).child(role));
            });
          return p.invited && i > 0 && !visible[i - 1].invited
            ? div().w_full().border_t(2).border_color(colors.field).child(row) : row;
        }, {scrollTo:this.memberFocus.is_focused() ? cursor : null}).size_full()
          .on_item_click((id, cx) => {
            this.focusedMember = id;
            if (candidates.get(id)?.thirdParty) {
              this.thirdPartyEvent = id; this.error = ""; cx.notify(); return;
            }
            this.run(cx, () => openProfile(id));
          })))
        .child(Scrollbar.vertical(listId).absolute().inset_0()))
      .when(!!this.error, el => el.child(div().text_size(12).child(this.error)));
  }
}
