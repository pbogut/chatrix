import { div } from "gpui-kit";
import { Button, h_flex, v_flex, InputState, Input } from "gpui-base";
import { createPoll, isGuest, openSettings, voteInPoll } from "chatrix";
export { pollCard } from "./poll-card.js";

export function activatePollVote(room, key, findRow) {
  if (isGuest()) return openSettings("register");
  const [id, answer] = JSON.parse(key.slice("vote:".length));
  const poll = findRow(id)?.poll;
  if (!room?.canVote || !poll || poll.ended || !poll.answers.some(a => a.id === answer && !a.selected)) return;
  return voteInPoll(room.id, id, [answer]);
}

export function voteChoices(poll, selected, button, submit) {
  if (poll.ended) return div().child("Poll ended");
  return h_flex().gap(5).flex_wrap().children(poll.answers.map(a =>
    button((selected.has(a.id) ? "✓ " : "") + a.text, cx => {
      if (selected.has(a.id)) selected.delete(a.id);
      else {
        if (poll.maxSelections === 1) selected.clear();
        if (selected.size < poll.maxSelections) selected.add(a.id);
      }
      cx.notify();
    })))
    .when(!!selected.size, el => el.child(button("Submit vote", submit)));
}

export class PollEditor {
  constructor() {
    this.question = InputState.new({placeholder:"Question"});
    this.answers = ["First option", "Second option"].map(placeholder => InputState.new({placeholder}));
    this.hidden = false;
  }
  render(room, thread, colors, close) {
    const poll = this;
    const button = (id, label, action) => Button.new(id).accessibility_label(label).p(5).cursor_pointer().rounded(5)
      .bg(colors.button).text_color(colors.buttonText).on_click((_, cx) => action(cx)).child(label);
    const field = state => Input.new(state).h(34).px(6).rounded(4).bg(colors.field);
    return v_flex().w(320).max_w_full().p(10).gap(6).bg(colors.panel).text_color(colors.text)
        .child(div().font_semibold().child("Create poll"))
        .child(field(poll.question).w_full())
        .child(v_flex().id("poll-options").max_h(220).overflow_y_scrollbar().gap(4)
          .children(poll.answers.map((answer, i) => h_flex().items_center().gap(4)
            .child(field(answer).flex_1()).when(poll.answers.length > 2, el =>
              el.child(button("remove-" + i, "Remove", cx => { poll.answers.splice(i, 1); cx.notify(); }))))))
        .when(poll.answers.length < 20, el => el.child(button("add-answer", "Add option", cx => {
          poll.answers.push(InputState.new({placeholder:"Option"})); cx.notify();
        })))
        .child(button("disclosure", poll.hidden ? "Poll type: hidden" : "Poll type: open", cx => {
          poll.hidden = !poll.hidden; cx.notify();
        }))
        .child(poll.hidden ? "Results appear when the poll ends." : "Voters see the results after voting.")
        .when(!!poll.error, el => el.child(poll.error))
        .child(h_flex().gap(6)
          .child(button("discard-poll", "Cancel", close))
          .child(button("post-poll", poll.sending ? "Posting…" : "Post poll", cx => {
            if (poll.sending) return;
            poll.sending = true; poll.error = ""; cx.notify();
            cx.spawn(async cx => {
              try {
                const answers = poll.answers.map(answer => answer.value());
                if (thread) await createPoll(room, poll.question.value(), answers, poll.hidden, thread);
                else await createPoll(room, poll.question.value(), answers, poll.hidden);
                close(cx);
              } catch (e) { poll.error = String(e); }
              poll.sending = false; cx.notify();
            });
          })));
  }
}
