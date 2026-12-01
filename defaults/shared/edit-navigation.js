import { moveMessageEdit } from "chatrix";

export function bindEditKeys(cx, context, editing) {
  const keys = [{keystroke:"up", action:"edit-previous", context:context + " > Input"}];
  if (editing) keys.push({keystroke:"down", action:"edit-next", context:context + " > Input"});
  cx.bind_keys(keys);
}

export function editKey(input, room, thread, from, direction, cx) {
  const {start, end} = input.selected_range();
  const boundary = direction === "previous" ? 0 : input.value().length;
  if (start === end && start === boundary) {
    const result = thread ? moveMessageEdit(room, direction, from, thread) : moveMessageEdit(room, direction, from);
    if (result !== null) { cx.notify(); return result; }
  }
  cx.propagate();
  return null;
}
