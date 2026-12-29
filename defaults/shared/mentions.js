import { div } from "gpui-kit";
import { Button, h_flex, v_flex, Popup } from "gpui-base";
import { contactLabel, members, mentionMarkup, mentionSpans, draftRoomMentions, roomMentionPositions, rooms, emojiSuggestions, presentation, selectedRoom, recallComposerDraft, setComposerDraft } from "chatrix";
import { composerDraft, threadConversation, takeComposerCaret, messageEditDraft, setMessageEditDraft } from "chatrix";
import { avatar } from "./avatar.js";
import { formatDraft } from "./format.js";
import { replaceEmoticon } from "./emoticons.js";
import { bindEditKeys, editKey } from "./edit-navigation.js";
import { Spellcheck } from "./spelling.js";
import { translator } from "./language.js";

const delimiters = {'"':'"', "_":"_", "`":"`", "'":"'", "*":"*", "~":"~", "$":"$", "(":")", "[":"]", "{":"}", "<":">"};

const atRoom = {id:"@room", text:"@room", label:"@room"};
// Four component values per compact token, plus the snapshot and selection.
const maxTokens = 1000, maxLength = 65536;
function roomChoice() {
  const id = selectedRoom();
  return rooms().find(room => room.id === id && room.canNotifyRoom && room.canSendMessages);
}

export function roomTokens(input, tokens = input.tokens()) {
  return tokens.filter(span => span.token.id === atRoom.id).map(span => span.range.start);
}

export class MentionCompletion {
  constructor(input, cx, editing = false) {
    this.input = input;
    this.editing = editing;
    if (!editing) this.spelling = new Spellcheck(input, cx);
    this.highlight = 0;
    if (!editing) {
      bindEditKeys(cx, "ChatrixComposer", false);
      cx.bind_keys([
        {keystroke:"ctrl-alt-up", action:"history-older", context:"ChatrixComposer > Input"},
        {keystroke:"ctrl-alt-down", action:"history-newer", context:"ChatrixComposer > Input"},
      ]);
    }
    cx.bind_keys(["escape", "up", "down", "tab"].map(key => ({
      keystroke:key, action:"mention-" + key, context:"ChatrixMention > Input",
    })));
    input.on("change", (_, cx) => {
      if (this.recovery || input.value().length > maxLength) return;
      this.restoreCaret?.cancel();
      this.restoreCaret = null;
      if (input.value() !== this.restoredText) {
        this.restoredText = null;
        if (!editing && presentation().autoReplaceEmoji) replaceEmoticon(input, false);
      }
      this.dismissed = null; this.highlight = 0;
      this.delay?.cancel();
      this.delay = null;
      const delay = presentation().autocompleteDelay;
      if (!this.showing && delay && this.query()) {
        this.delay = cx.timer.after(delay, cx => { this.delay = null; cx.notify(); });
      }
      cx.notify();
    });
  }
  matches(positions) {
    return this.positions?.length === positions.length && positions.every((p, i) => p === this.positions[i]);
  }
  prepareSend(room, thread = null) {
    // Check before auto-replacement can write back a superseded draft.
    const text = this.input.value();
    if (this.recovery || text !== this.savedText(thread)) return false;
    const positions = draftRoomMentions(thread);
    if (!this.matches(positions)) {
      this.install(text, positions, this.input.selected_range());
      // A clear can send silently. Show newly selected pills before Send.
      if (this.recovery || positions.length) return false;
    }
    if (presentation().autoReplaceEmoji && replaceEmoticon(this.input, true)) this.saveDraft(room, thread);
    return !this.recovery;
  }
  submissionTokens(thread) {
    // A native edit can move a stale pill onto a newly selected offset.
    // Require the whole selection we started editing to still be current.
    return this.matches(draftRoomMentions(thread)) ? roomTokens(this.input) : [];
  }
  livePositions(text) {
    const tokens = this.input.tokens();
    const positions = roomTokens(this.input, tokens);
    const remaining = maxTokens - positions.length;
    // Pasted Markdown has no native pills. Only parse when the text can
    // fit enough canonical links to exceed the remaining token budget.
    if (text.length > maxLength || tokens.length > maxTokens ||
        (text.length > remaining * "](<https://matrix.to/#/".length && mentionSpans(text).length > remaining)) {
      this.recover(text);
    }
    return positions;
  }
  reconcileTyping(text, saved, positions) {
    const selection = this.input.selected_range();
    if (text !== saved && positions.length) {
      // Protect an oversized replacement before writing an older input back.
      this.install(saved, positions, null);
      if (this.recovery) return null;
    }
    // Keep new typing, but never move stale alerts onto other occurrences.
    const next = text === saved ? positions : [];
    this.install(text, next, selection);
    return next;
  }
  saveDraft(room, thread = null) {
    // A native change can arrive after a mod replaced the saved body,
    // before render has installed it. Leave that replacement intact.
    if (this.recovery || this.draftText !== this.savedText(thread)) return;
    const text = this.input.value();
    const saved = draftRoomMentions(thread);
    const positions = this.matches(saved) ? this.livePositions(text) : this.reconcileTyping(text, this.draftText, saved);
    if (!positions) return;
    setComposerDraft(room, text, thread, positions);
    this.positions = positions;
    this.draftText = text;
  }
  savedText(thread) {
    if (!thread) return composerDraft();
    const current = threadConversation();
    return current?.root === thread ? current.draft : null;
  }
  syncDraft(text, positions, changed, cx, room = null) {
    if (changed || this.draftText !== text || (!this.recovery && this.input.value() !== text)) {
      this.restore(text, positions, cx, room ? takeComposerCaret(room) : null);
    } else if (!this.matches(positions)) {
      this.install(text, positions, this.recovery ? null : this.input.selected_range());
    }
  }
  openEdit(event, text, positions, thread = null) {
    this.editEvent = event;
    this.editText = text;
    this.thread = thread;
    this.restore(text, positions, null, thread ? null : text.length);
  }
  refreshEdit(edit) {
    if (edit.eventId !== this.editEvent) return;
    if (edit.text !== this.editText) {
      this.openEdit(edit.eventId, edit.text, edit.roomMentions, this.thread);
    } else if (!this.matches(edit.roomMentions)) {
      this.install(edit.text, edit.roomMentions, this.input.selected_range());
    }
  }
  editTokens(action = "confirm") {
    if (this.recovery) return null;
    const edit = messageEditDraft(this.thread);
    if (!edit?.rowId || edit.eventId !== this.editEvent) return null;
    const text = this.input.value();
    if (edit.text !== this.editText && edit.text !== text) return null;
    if (!this.matches(edit.roomMentions)) {
      const positions = this.reconcileTyping(text, edit.text, edit.roomMentions);
      if (this.recovery) return action === "save" ? positions : null;
      if (action === "confirm" && positions.length) return null;
    }
    const positions = this.livePositions(text);
    return this.recovery && action !== "save" ? null : positions;
  }
  saveEdit(room) {
    // Capture the paste before recovery removes the native editor.
    const text = this.input.value();
    const positions = this.editTokens("save");
    if (!positions) return;
    setMessageEditDraft(room, this.editEvent, text, this.thread, positions);
    this.editText = text;
    this.positions = positions;
  }
  recover(text) {
    this.recovery = {text};
    this.input.set_value("");
    this.restoreCaret?.cancel();
    this.delay?.cancel();
    this.spelling?.delay?.cancel();
  }
  recoveryControls(room, thread) {
    const snapshot = this.recovery;
    const t = translator(presentation().language);
    const label = t(this.editing ? "Copy full edit" : "Copy full draft");
    return v_flex().flex_1().gap(4).text_size(13)
      .child(t("Can't open this draft safely. Sending is disabled."))
      .child(h_flex().gap(10)
        .child(Button.new("copy-draft").accessibility_label(label).child(label)
          .on_click((_, cx) => {
            cx.write_to_clipboard(snapshot.text);
            snapshot.copied = true;
            cx.notify();
          }))
        .when(!this.editing && snapshot.copied, row => row.child(Button.new("discard-draft")
          .accessibility_label(t("Discard draft")).child(t("Discard draft")).on_click(() => {
            if (room === selectedRoom() && this.recovery === snapshot && this.savedText(thread) === snapshot.text
                && this.matches(draftRoomMentions(thread))) setComposerDraft(room, "", thread, []);
          }))));
  }
  // An offsets-only refresh preserves the caret and any open completion.
  install(text, positions, selection) {
    if (!this.editing) this.draftText = text;
    this.positions = positions;
    if (text.length > maxLength || positions.length > maxTokens) return this.recover(text);
    const members = mentionSpans(text);
    if (members.length > maxTokens) return this.recover(text);
    const tokens = [];
    let next = 0;
    const appendMember = ({start, end, user}) => tokens.push([start, end, user]);
    for (const start of [...new Set(positions)].sort((a, b) => a - b)) {
      while (members[next]?.end <= start) appendMember(members[next++]);
      const end = start + atRoom.text.length;
      if (text.slice(start, end) === atRoom.text && !(members[next]?.start < end)) {
        tokens.push([start, end, atRoom.id]);
      }
    }
    if (tokens.length + members.length - next > maxTokens) return this.recover(text);
    while (next < members.length) appendMember(members[next++]);
    // Install the complete snapshot now. A delayed write can overwrite a
    // selection from another mod, or lose a pill on the first keystroke.
    try {
      this.input.set_value({text, tokens, selection});
    } catch {
      // Native validation can reject a token splitting a grapheme.
      return this.recover(text);
    }
    if (this.input.value() !== text) return this.recover(text);
    this.recovery = null;
  }
  restore(text, positions, cx = null, caret = null) {
    this.restoreCaret?.cancel();
    this.restoreCaret = null;
    this.delay?.cancel();
    this.delay = null;
    this.showing = false;
    this.visibleChoice = null;
    this.restoredText = text;
    const offset = caret ?? (this.editing ? 0 : text.length);
    this.install(text, positions, {start:offset, end:offset});
    this.dismissed = text;
    if (this.recovery || !text || this.editing || caret === null) return;
    const placeCaret = () => {
      if (this.input.value() !== text || this.positions !== positions) return;
      this.input.focus();
    };
    if (cx) this.restoreCaret = cx.timer.after(0, placeCaret);
    else placeCaret();
  }
  recall(direction, thread) {
    if (this.recovery || this.input.value() !== this.savedText(thread)) return;
    const room = selectedRoom();
    const step = way => thread ? recallComposerDraft(room, way, thread) : recallComposerDraft(room, way);
    const text = step(direction);
    if (text === null) return;
    this.restore(text, draftRoomMentions(thread));
    if (this.recovery && direction === "older") {
      // Discarding a recalled entry would also clear the unsent original.
      const previous = step("newer");
      if (previous !== null) this.restore(previous, draftRoomMentions(thread));
    }
  }
  query() {
    const text = this.input.value(), {start:anchor, end} = this.input.selected_range();
    if (this.dismissed === text || anchor !== end) return null;
    if (end < text.length && !/\s/.test(text[end])) return null;
    const before = text.slice(0, end);
    const member = /(?:^|\s)(@[^\s@()[\]<>]*)$/.exec(before);
    const match = member || /(?:^|\s)(:[+\w-]{2,}:?)$/.exec(before);
    if (!match || (!member && !presentation().suggestEmoji)) return null;
    const start = end - match[1].length;
    if (this.input.tokens().some(t => t.range.start < end && t.range.end > start)) return null;
    const room = member && match[1].length > 1
      && ["@room", "@channel", "@everyone", "@here"].some(word => word.startsWith(match[1]))
      && roomMentionPositions(text.slice(0, start) + "@room" + text.slice(end)).includes(start);
    return {emoji:!member, room, term:match[1].slice(1).toLowerCase(), start, end};
  }
  choices(query) {
    if (!query) return [];
    if (query.emoji) return emojiSuggestions(query.term);
    const users = members().filter(m => [m.name, m.id.slice(1), contactLabel(m.id)]
      .some(value => value && value.toLowerCase().includes(query.term))).slice(0, 8);
    const room = query.room && roomChoice();
    if (room) users.push({id:atRoom.id, room:room.id, avatar:room.avatar, name:room.name, dmPartner:room.dmPartner});
    return users;
  }
  choose(choice) {
    const query = this.query();
    if (!query || !choice || query.emoji !== !!choice.emoji) return false;
    // Tab, Enter and clicks can all run before a replacement is rendered.
    if (this.recovery || (!this.editing && this.input.value() !== this.savedText(this.thread))) return true;
    // A mod can turn the query itself into a pill before Enter. Consume
    // that key without replacing the new pill or submitting the edit.
    if (this.editEvent && (!this.editTokens("complete") || !this.query())) return true;
    const range = {start:query.start, end:query.end};
    if (choice.emoji) {
      this.input.set_selected_range(range);
      this.input.replace(choice.emoji);
    } else if (choice.room) {
      if (!query.room || this.delay || !this.showing || roomChoice()?.id !== choice.room) return false;
      if (!this.editing) {
        // A mod may have replaced the selection while the picker was open.
        // Apply the new choice to that draft, even before the next render.
        const saved = draftRoomMentions(this.thread);
        if (!this.matches(saved)) this.restore(this.input.value(), saved);
        if (this.recovery) return true;
      }
      this.input.replace_range_with_token(range, atRoom);
    } else {
      this.input.replace_range_with_token(range, {id:choice.id, text:mentionMarkup(choice.id), label:choice.id});
      if (range.start === 0 && presentation().insertTrailingColon) this.input.replace(":");
    }
    if (this.input.selected_range().end === this.input.value().length) this.input.replace(" ");
    this.input.focus();
    return true;
  }
  complete() {
    if (this.recovery) return true;
    const choice = this.choices(this.query())[this.highlight];
    if (choice?.room && this.visibleChoice !== atRoom.id) return false;
    return !this.delay && this.choose(choice);
  }
  editor(editor, colors, enabled = true, thread = null, cx) {
    this.thread = thread;
    if (this.recovery) return this.recoveryControls(selectedRoom(), thread);
    const choices = enabled ? this.choices(this.query()) : [];
    this.showing = choices.length > 0 && !this.delay;
    this.visibleChoice = this.showing ? choices[this.highlight]?.id : null;
    const showAvatar = presentation().showMentionAvatars;
    const pill = (user, name, picture, label = name) => h_flex().items_center().gap(3).rounded(6).px(3).bg(colors.selected)
      .when(showAvatar, el => el.child(avatar(picture, name, user, 16))).child(div().text_size(13).child(label));
    editor.token(({token}) => {
      if (token.id === atRoom.id) {
        const room = roomChoice();
        return room ? pill(room.dmPartner || room.id, room.name, room.avatar, atRoom.label) : div().child(atRoom.label);
      }
      const member = members().find(m => m.id === token.id);
      return pill(token.id, contactLabel(token.id) || member?.name || token.id, member?.avatar);
    });
    const wrapper = div().id(this.editing ? "edit-mention-input" : "mention-input").flex_1().min_w(0);
    if (choices.length) {
      const move = (by, cx) => {
        this.delay?.cancel(); this.delay = null;
        this.highlight = (this.highlight + choices.length + by) % choices.length;
        cx.notify();
      };
      wrapper.key_context("ChatrixMention")
        .on_action("mention-escape", (_, cx) => { this.dismissed = this.input.value(); cx.notify(); })
        .on_action("mention-up", (_, cx) => move(-1, cx))
        .on_action("mention-down", (_, cx) => move(1, cx))
        .on_action("mention-tab", (_, cx) => {
          const choice = choices[this.highlight];
          // Keep quick Tab completion for members and emoji in the composer.
          // Show the room warning before accepting a room-wide notification.
          if (this.delay && choice?.room) move(0, cx);
          else { this.choose(choice); cx.notify(); }
        });
    }
    const field = this.editing ? editor.w_full() : this.spelling.editor(editor.w_full(), colors, cx, enabled, thread);
    const withRoom = choices.some(m => m.room);
    if (withRoom) wrapper.on_size_change(({width}, cx) => { this.width = width; cx.notify(); });
    wrapper.child(Popup.new(this.editing ? "edit-mention-completion" : "mention-completion", field).anchor("bottom_left").w_full()
      .when(this.showing, el => el.content(v_flex().p(withRoom ? 12 : 6)
        .w(withRoom ? Math.min(490, Math.max(270, this.width || 270)) : 250).rounded(6).bg(colors.panel).text_color(colors.text)
        .children(choices.map((m, i) => {
          const name = m.emoji || m.room ? m.name : contactLabel(m.id) || m.name || m.id;
          const row = Button.new(m.emoji || m.id).w_full().justify_start().items_center().gap(6).p(4).rounded(5).cursor_pointer()
            .bg(i === this.highlight ? colors.selected : colors.panel).hover(row => row.bg(colors.field))
            .on_click((_, cx) => { this.choose(m); cx.notify(); });
          if (m.emoji) return row.accessibility_label("Insert " + name).child(m.emoji)
            .child(div().truncate().child(m.shortcode ? ":" + m.shortcode + ":" : name));
          if (m.room) return v_flex().gap(10)
            .child(div().text_size(15).text_color(colors.muted).child("❗️ Room Notification"))
            .child(row.accessibility_label("@room: Notify the whole room").rounded(18).px(6).h(34)
              .child(avatar(m.avatar, name, m.dmPartner || m.room, 24)).child("@room")
              .child(div().flex_1()).child(div().truncate().text_size(14).text_color(colors.muted).child("Notify the whole room")));
          return row.accessibility_label("Mention " + name + " " + m.id)
            .child(avatar(m.avatar, name, m.id, 24)).child(v_flex().min_w(0).child(div().truncate().child(name))
              .child(div().truncate().text_size(12).text_color(colors.muted).child(m.id)));
         })))));
    if (!enabled || this.editing) return wrapper;
    const markdown = presentation().markdown;
    const editorKeys = div().id("composer-editor-keys").flex_1().min_w(0).key_context(markdown ? "ChatrixComposer ChatrixMarkdown" : "ChatrixComposer")
      .on_action("edit-previous", (_, cx) => {
        if (choices.length) { cx.propagate(); return; }
        editKey(this.input, selectedRoom(), thread, null, "previous", cx);
      });
    if (presentation().surroundWith) {
      editorKeys.on_key_down((event, cx) => {
        const prefix = event.key_char;
        if (!Object.hasOwn(delimiters, prefix)) return;
        const {start, end} = this.input.selected_range();
        if (start === end) return;
        formatDraft(this.input, prefix, delimiters[prefix]);
        cx.stop_propagation();
      });
    }
    for (const direction of ["older", "newer"]) {
      editorKeys.on_action("history-" + direction, () => this.recall(direction, thread));
    }
    return editorKeys.child(wrapper);
  }
}
