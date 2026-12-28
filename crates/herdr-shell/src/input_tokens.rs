//! Shared token data conversion for built-in and registered input state bindings.
use crate::{ComponentDataValue as Data, StateMethodDescriptor};
use anyhow::{anyhow, bail, Result};
use gpui::{App, Entity, Window};
use gpui_base::input::{
    EditorState, InlineToken, InlineTokenClickEvent, InlineTokenContext, InlineTokenError,
    InlineTokenHoverEvent, InputContent, InputState, Rope, RopeExt as _, TextareaState,
};
use std::rc::Rc;

#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) enum TextareaEditAction {
    Undo,
    Redo,
    Cut,
    Copy,
    Paste,
    PasteAndMatchStyle,
    SelectAll,
}

impl TextareaEditAction {
    pub(crate) fn parse(action: &str) -> Result<Self> {
        Ok(match action {
            "undo" => Self::Undo,
            "redo" => Self::Redo,
            "cut" => Self::Cut,
            "copy" => Self::Copy,
            "paste" => Self::Paste,
            "paste_and_match_style" => Self::PasteAndMatchStyle,
            "select_all" => Self::SelectAll,
            _ => bail!("unknown textarea editing action"),
        })
    }

    pub(crate) fn action(self) -> Box<dyn gpui::Action> {
        use gpui_base::input;
        match self {
            Self::Undo => Box::new(input::Undo),
            Self::Redo => Box::new(input::Redo),
            Self::Cut => Box::new(input::Cut),
            Self::Copy => Box::new(input::Copy),
            Self::Paste => Box::new(input::Paste),
            Self::PasteAndMatchStyle => Box::new(input::PasteAndMatchStyle),
            Self::SelectAll => Box::new(input::SelectAll),
        }
    }
}

fn object(fields: impl IntoIterator<Item = (&'static str, Data)>) -> Data {
    Data::Object(
        fields
            .into_iter()
            .map(|(key, value)| (key.into(), value))
            .collect(),
    )
}
fn field<'a>(value: &'a Data, name: &str) -> Result<&'a Data> {
    let Data::Object(fields) = value else {
        bail!("expected a plain object");
    };
    fields
        .iter()
        .find(|(key, _)| key == name)
        .map(|(_, v)| v)
        .ok_or_else(|| anyhow!("missing `{name}`"))
}
fn string(value: &Data) -> Result<&str> {
    if let Data::String(value) = value {
        Ok(value)
    } else {
        bail!("expected a string")
    }
}
fn token(value: &Data) -> Result<InlineToken> {
    let result = InlineToken::new(
        string(field(value, "id")?)?.to_owned(),
        string(field(value, "text")?)?.to_owned(),
    );
    Ok(if let Ok(label) = field(value, "label") {
        result.with_label(string(label)?.to_owned())
    } else {
        result
    })
}
fn byte_offset(text: &str, value: &Data) -> Result<usize> {
    let Data::Number(offset) = value else {
        return Err(InlineTokenError::InvalidRange.into());
    };
    if !offset.is_finite() || *offset < 0. || offset.fract() != 0. || *offset > text.len() as f64 {
        return Err(InlineTokenError::InvalidRange.into());
    }
    let target = *offset as usize;
    let mut utf16 = 0;
    for (ix, ch) in text.char_indices() {
        if utf16 == target {
            return Ok(ix);
        }
        utf16 += ch.len_utf16();
        if utf16 > target {
            return Err(InlineTokenError::InvalidBoundary.into());
        }
    }
    if utf16 == target {
        Ok(text.len())
    } else {
        Err(InlineTokenError::InvalidRange.into())
    }
}
fn range(text: &str, value: &Data) -> Result<std::ops::Range<usize>> {
    let range =
        byte_offset(text, field(value, "start")?)?..byte_offset(text, field(value, "end")?)?;
    if range.start > range.end {
        return Err(InlineTokenError::InvalidRange.into());
    }
    Ok(range)
}

pub(crate) fn underline_textarea(
    entity: &Entity<TextareaState>,
    args: &[Data],
    cx: &mut App,
) -> Result<()> {
    let [Data::String(text), Data::Array(ranges), Data::String(color)] = args else {
        bail!("set_underlines expects text, UTF-16 ranges and a color");
    };
    let ranges = ranges
        .iter()
        .map(|value| range(text, value))
        .collect::<Result<Vec<_>>>()?;
    let color = crate::value::Bridged::Str(color.clone()).as_color()?;
    entity.update(cx, |state, cx| {
        state.set_underlines(text, ranges, color, cx)
    });
    Ok(())
}
fn decode_content(value: &Data) -> Result<InputContent> {
    let text = string(field(value, "text")?)?;
    let Data::Array(tokens) = field(value, "tokens")? else {
        bail!("content.tokens must be an array");
    };
    let mut content = InputContent::new(text.to_owned());
    for span in tokens {
        let (range, token) = if let Data::Array(parts) = span {
            let [start, end, id] = parts.as_slice() else {
                bail!("expected [start, end, id]");
            };
            let range = byte_offset(text, start)?..byte_offset(text, end)?;
            let source = text
                .get(range.clone())
                .ok_or(InlineTokenError::InvalidRange)?;
            let id = string(id)?.to_owned();
            (
                range,
                InlineToken::new(id.clone(), source.to_owned()).with_label(id),
            )
        } else {
            (
                range(text, field(span, "range")?)?,
                token(field(span, "token")?)?,
            )
        };
        content = content.with_token(range, token)?;
    }
    Ok(content)
}
fn token_data(token: &InlineToken) -> Data {
    object([
        ("id", Data::String(token.id().to_string())),
        ("text", Data::String(token.text().to_string())),
        ("label", Data::String(token.label().to_string())),
    ])
}
fn range_data(text: &str, range: std::ops::Range<usize>) -> Data {
    object([
        (
            "start",
            Data::Number(text[..range.start].encode_utf16().count() as f64),
        ),
        (
            "end",
            Data::Number(text[..range.end].encode_utf16().count() as f64),
        ),
    ])
}
fn content_data(content: &InputContent) -> Data {
    object([
        ("text", Data::String(content.text().to_string())),
        (
            "tokens",
            Data::Array(
                content
                    .tokens()
                    .iter()
                    .map(|span| {
                        object([
                            ("range", range_data(content.text(), span.range())),
                            ("token", token_data(span.token())),
                        ])
                    })
                    .collect(),
            ),
        ),
    ])
}

fn rope_range_data(text: &Rope, range: std::ops::Range<usize>) -> Data {
    object([
        (
            "start",
            Data::Number(text.offset_to_offset_utf16(range.start) as f64),
        ),
        (
            "end",
            Data::Number(text.offset_to_offset_utf16(range.end) as f64),
        ),
    ])
}

/// Plain JS renderer context. Range coordinates follow JavaScript strings.
pub fn inline_token_context_data(token: &InlineTokenContext, text: &Rope) -> Data {
    object([
        ("token", token_data(token.token())),
        ("range", rope_range_data(text, token.range())),
        ("selected", Data::Boolean(token.is_selected())),
        ("disabled", Data::Boolean(token.is_disabled())),
        ("readonly", Data::Boolean(token.is_readonly())),
        (
            "line_height",
            Data::Number(f32::from(token.line_height()) as f64),
        ),
        (
            "available_width",
            Data::Number(f32::from(token.available_width()) as f64),
        ),
    ])
}
/// Plain JS activation event, with current token identity and pointer modifiers.
pub fn inline_token_click_data(event: &InlineTokenClickEvent, text: &Rope) -> Data {
    let modifiers = event.click().modifiers();
    let bounds = event.bounds();
    object([
        ("token", token_data(event.token())),
        ("range", rope_range_data(text, event.range())),
        (
            "bounds",
            object([
                ("x", Data::Number(f32::from(bounds.origin.x) as f64)),
                ("y", Data::Number(f32::from(bounds.origin.y) as f64)),
                ("width", Data::Number(f32::from(bounds.size.width) as f64)),
                ("height", Data::Number(f32::from(bounds.size.height) as f64)),
            ]),
        ),
        (
            "modifiers",
            object([
                ("shift", Data::Boolean(modifiers.shift)),
                ("alt", Data::Boolean(modifiers.alt)),
                ("control", Data::Boolean(modifiers.control)),
                ("platform", Data::Boolean(modifiers.platform)),
            ]),
        ),
    ])
}

/// Plain JS hover event, with current token identity and presence. Entry
/// coordinates come from the current text; an exit delivered after the text
/// changed reuses the UTF-16 coordinates captured at entry.
pub fn inline_token_hover_data(event: &InlineTokenHoverEvent, text: &Rope) -> Data {
    let range = if event.is_hovered() {
        rope_range_data(text, event.range())
    } else {
        let (start, end) = event.range_utf16();
        object([
            ("start", Data::Number(start as f64)),
            ("end", Data::Number(end as f64)),
        ])
    };
    let bounds = event.bounds();
    object([
        ("token", token_data(event.token())),
        ("range", range),
        ("hovered", Data::Boolean(event.is_hovered())),
        (
            "bounds",
            object([
                ("x", Data::Number(f32::from(bounds.origin.x) as f64)),
                ("y", Data::Number(f32::from(bounds.origin.y) as f64)),
                ("width", Data::Number(f32::from(bounds.size.width) as f64)),
                ("height", Data::Number(f32::from(bounds.size.height) as f64)),
            ]),
        ),
    ])
}

pub(crate) const METHODS: &[(&str, &str, bool)] = &[
    ("value", "(): string", true),
    ("set_value", "(value: string | InputSnapshot): void", false),
    ("content", "(): InputContent", true),
    ("tokens", "(): InlineTokenSpan[]", true),
    ("replace_with_token", "(token: InlineToken): void", false),
    (
        "replace_range_with_token",
        "(range: InputRange, token: InlineToken): void",
        false,
    ),
    ("set_selected_range", "(range: InputRange): void", false),
    ("selected_range", "(): InputRange", true),
    (
        "selection_anchor",
        "(): {x: number; y: number} | null",
        true,
    ),
    ("replace", "(text: string): void", false),
    (
        "apply_edits",
        "(edits: {range: InputRange; text: string}[], selection: InputRange): void",
        false,
    ),
    (
        "surround_selection",
        "(prefix: string, suffix: string, toggle?: boolean, expanded?: InputRange): void",
        false,
    ),
    (
        "prefix_selected_lines",
        "(prefix: string, before?: string, after?: string): void",
        false,
    ),
];

macro_rules! state_binding {
    ($state:ty, $invoke:ident, $methods:ident) => {
        pub(crate) fn $invoke(
            entity: &Entity<$state>,
            name: &str,
            args: &[Data],
            window: &mut Window,
            cx: &mut App,
        ) -> Result<Data> {
            match (name, args) {
                ("selection_anchor", []) => {
                    Ok(entity
                        .read(cx)
                        .selection_anchor()
                        .map_or(Data::Null, |point| {
                            object([
                                ("x", Data::Number(f32::from(point.x) as f64)),
                                ("y", Data::Number(f32::from(point.y) as f64)),
                            ])
                        }))
                }
                ("value", []) => Ok(Data::String(entity.read(cx).value().to_string())),
                ("content", []) => Ok(content_data(&entity.read(cx).content())),
                ("tokens", []) => {
                    Ok(field(&content_data(&entity.read(cx).content()), "tokens")?.clone())
                }
                ("set_value", [value]) => {
                    let content = match value {
                        Data::String(text) => InputContent::new(text.to_owned()),
                        value => decode_content(value)?,
                    };
                    // Validate against the incoming text before replacing anything.
                    let selection = field(value, "selection")
                        .ok()
                        .filter(|value| !matches!(value, Data::Null))
                        .map(|selected| range(content.text(), selected))
                        .transpose()?;
                    if selection.is_some()
                        && entity.read(cx).is_single_line()
                        && content.text().contains(['\r', '\n'])
                    {
                        bail!("a single-line selection requires text without line breaks");
                    }
                    entity.update(cx, |state, cx| {
                        state.set_value(content, window, cx);
                        if let Some(selection) = selection {
                            state.set_selected_range(selection, cx);
                        }
                    });
                    Ok(Data::Null)
                }
                ("replace_with_token", [value]) => {
                    let token = token(value)?;
                    entity.update(cx, |state, cx| state.replace_with_token(token, window, cx))?;
                    Ok(Data::Null)
                }
                ("replace_range_with_token", [value, new_token]) => {
                    let range = range(&entity.read(cx).value(), value)?;
                    let token = token(new_token)?;
                    entity.update(cx, |state, cx| {
                        state.replace_range_with_token(range, token, window, cx)
                    })?;
                    Ok(Data::Null)
                }
                ("set_selected_range", [value]) => {
                    let range = range(&entity.read(cx).value(), value)?;
                    entity.update(cx, |state, cx| state.set_selected_range(range, cx));
                    Ok(Data::Null)
                }
                ("selected_range", []) => {
                    let state = entity.read(cx);
                    Ok(range_data(&state.value(), state.selected_range()))
                }
                ("replace", [text]) => {
                    let text = string(text)?;
                    entity.update(cx, |state, cx| state.replace(text, window, cx));
                    Ok(Data::Null)
                }
                ("surround_selection", [prefix, suffix, rest @ ..]) => {
                    let (prefix, suffix) = (string(prefix)?, string(suffix)?);
                    let (toggle, expanded) = match rest {
                        [] => (false, None),
                        [Data::Boolean(toggle)] => (*toggle, None),
                        [Data::Boolean(toggle), expanded] => {
                            (*toggle, Some(range(&entity.read(cx).value(), expanded)?))
                        }
                        _ => bail!("expected an optional toggle boolean and expanded range"),
                    };
                    entity.update(cx, |state, cx| {
                        state.surround_selection(prefix, suffix, toggle, expanded, window, cx)
                    })?;
                    Ok(Data::Null)
                }
                ("apply_edits", [Data::Array(values), selected]) => {
                    let mut text = entity.read(cx).value().to_string();
                    let mut edits = values
                        .iter()
                        .map(|value| {
                            Ok((
                                range(&text, field(value, "range")?)?,
                                string(field(value, "text")?)?.to_owned(),
                            ))
                        })
                        .collect::<Result<Vec<_>>>()?;
                    edits.sort_by_key(|(range, _)| range.start);
                    if edits.windows(2).any(|pair| {
                        pair[0].0.end > pair[1].0.start || pair[0].0.start == pair[1].0.start
                    }) {
                        bail!("input edits must be disjoint");
                    }
                    for (range, replacement) in edits.iter().rev() {
                        text.replace_range(range.clone(), replacement);
                    }
                    let selected = range(&text, selected)?;
                    entity.update(cx, |state, cx| {
                        state.apply_edits(&edits, selected, window, cx)
                    })?;
                    Ok(Data::Null)
                }
                ("prefix_selected_lines", [prefix, rest @ ..]) => {
                    let prefix = string(prefix)?;
                    let (before, after) = match rest {
                        [] => ("", ""),
                        [before] => (string(before)?, ""),
                        [before, after] => (string(before)?, string(after)?),
                        _ => bail!("expected a prefix and optional before/after strings"),
                    };
                    entity.update(cx, |state, cx| {
                        state.prefix_selected_lines(prefix, before, after, window, cx)
                    })?;
                    Ok(Data::Null)
                }
                _ => bail!("invalid arguments for input state operation `{name}`"),
            }
        }
        /// Retained input operations for component adapters. All ranges use UTF-16.
        pub fn $methods() -> Vec<StateMethodDescriptor> {
            METHODS
                .iter()
                .map(|&(name, signature, readonly)| {
                    StateMethodDescriptor::new::<Entity<$state>>(
                        name,
                        signature,
                        move |entity, args, window, cx| $invoke(entity, name, args, window, cx),
                    )
                    .with_readonly(readonly)
                })
                .collect()
        }
    };
}
state_binding!(InputState, invoke_input, input_token_state_methods);
state_binding!(TextareaState, invoke_textarea, textarea_token_state_methods);

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{ScriptView, ShellRuntime};
    use gpui::{AppContext as _, TestAppContext};

    #[gpui::test]
    fn compact_tokens_restore_atomically_within_plain_data_limits(cx: &mut TestAppContext) {
        cx.update(crate::init);
        let runtime = ShellRuntime::new_isolated().unwrap();
        cx.update(|cx| runtime.set_global(cx));
        let view_type = runtime
            .load_source(
                "long-draft",
                r#"
import { View } from "gpui-kit";
import { TextareaState, Textarea } from "gpui-base";
export default class Draft extends View {
  init() { this.input = TextareaState.new(); }
  render() {
    if (!this.input.value()) {
      const many = Array.from({length:1000}, (_, i) => [3+i, 4+i, "x"]);
      this.input.set_value({text:"🌱 " + "x".repeat(1000), tokens:many, selection:{start:3,end:1003}});
      const selected = this.input.selected_range();
      if (this.input.tokens().length !== many.length || selected.start !== 3 || selected.end !== 1003)
        throw new Error("large selection changed");
      const link = "[@b:t](<https://matrix.to/#/@b:t>)";
      const prefix = "🌱 " + (link + " ").repeat(147);
      const text = prefix + "🍃 @room @room";
      const tokens = Array.from({length:147}, (_, i) => {
        const start = 3 + i * (link.length + 1);
        return [start, start + link.length, "@b:t"];
      });
      const caret = prefix.length + 2;
      const selection = {start:caret, end:caret};
      const first = text.indexOf("@room");
      this.input.set_value({text, tokens:[...tokens, [first, first+5, "@room"]], selection});
      const rich = this.input.content();
      const member = rich.tokens[146].token;
      if (member.text !== link || member.label !== "@b:t" || member.id !== "@b:t")
        throw new Error("invalid token expansion");
      for (const bad of [
        {text, tokens:rich.tokens.slice(0,147)},
        {text:"🌻".repeat(262145), tokens:[]},
        {text, tokens:[...tokens, [1,2,"bad"]]},
        {text, tokens:[...tokens, [4,5,"bad"]]},
        {text, tokens:[[3,2,"bad"]]},
        {text, tokens:[[3,4]]},
        {text, tokens, selection:{start:1,end:1}},
      ]) {
        let rejected = false;
        try { this.input.set_value(bad); } catch (_) { rejected = true; }
        if (!rejected || this.input.value() !== text || this.input.tokens().length !== 148 ||
            this.input.selected_range().start !== caret) throw new Error("non-atomic rejection");
      }
      this.input.set_value({text, tokens:[...tokens, [first+6, first+11, "@room"]],
        selection:this.input.selected_range()});
    }
    return Textarea.new(this.input).h(80);
  }
}
"#,
            )
            .unwrap();
        let render_runtime = runtime.clone();
        let (_, context) = cx.add_window_view(move |window, cx| {
            let object = render_runtime.instantiate(&view_type, window, cx).unwrap();
            let view = cx.new(|_| ScriptView::new(render_runtime, object));
            crate::root::ShellRoot::new(view.into(), window, cx)
        });
        context.update(|window, cx| window.draw(cx).clear(cx));
        let input = runtime.entities().first_textarea().unwrap();
        context.update(|window, cx| {
            input.update(cx, |state, cx| {
                state.replace("!", window, cx);
                assert!(state.value().ends_with("🍃! @room @room"));
                assert_eq!(state.tokens().len(), 148);
                assert_eq!(state.tokens()[147].range().end, state.value().len());
            });
        });
    }

    #[gpui::test]
    fn textarea_restores_tokens_with_the_text_before_the_first_edit(cx: &mut TestAppContext) {
        cx.update(crate::init);
        let runtime = ShellRuntime::new_isolated().unwrap();
        cx.update(|cx| runtime.set_global(cx));
        let view_type = runtime
            .load_source(
                "restore-tokens",
                r#"
import { View } from "gpui-kit";
import { InputState, TextareaState, Textarea } from "gpui-base";
export default class Draft extends View {
  init() {
    this.input = TextareaState.new();
    const line = InputState.new({value:"before"});
    try { line.set_value({text:"a\nbc", tokens:[], selection:{start:2, end:3}}); }
    catch (_) { if (line.value() === "before") return; }
    throw new Error("accepted a selection across stripped line breaks");
  }
  render() {
    if (!this.input.value()) {
      const text = "🌻\n@room tail";
      const tokens = [{range:{start:3, end:8}, token:{id:"@room", text:"@room"}}];
      this.input.set_value({text, tokens, selection:undefined});
      if (this.input.selected_range().end !== 0) throw new Error("unexpected default caret");
      this.input.set_value({text, tokens, selection:{start:text.length, end:text.length}});
      let rejected = false;
      try {
        this.input.set_value({text:"🌻", tokens:[], selection:{start:1, end:1}});
      } catch (_) { rejected = true; }
      if (!rejected) throw new Error("accepted a split surrogate");
    }
    return Textarea.new(this.input).h(80);
  }
}
"#,
            )
            .unwrap();
        let render_runtime = runtime.clone();
        let (_, context) = cx.add_window_view(move |window, cx| {
            let object = render_runtime.instantiate(&view_type, window, cx).unwrap();
            let view = cx.new(|_| ScriptView::new(render_runtime, object));
            crate::root::ShellRoot::new(view.into(), window, cx)
        });
        context.update(|window, cx| window.draw(cx).clear(cx));
        let input = runtime.entities().first_textarea().unwrap();
        context.update(|window, cx| {
            input.update(cx, |state, cx| {
                assert_eq!(state.value().as_ref(), "🌻\n@room tail");
                state.replace("!", window, cx);
                assert_eq!(state.value().as_ref(), "🌻\n@room tail!");
                assert_eq!(state.tokens().len(), 1);
                assert_eq!(state.tokens()[0].range(), 5..10);
            });
        });
    }

    #[gpui::test]
    fn growing_textarea_keeps_pasted_caret_visible(cx: &mut TestAppContext) {
        cx.update(crate::init);
        let runtime = ShellRuntime::new_isolated().unwrap();
        cx.update(|cx| runtime.set_global(cx));
        let view_type = runtime
            .load_source(
                "growing-draft",
                r#"
import { View, div } from "gpui-kit";
import { TextareaState, Textarea } from "gpui-base";
export default class Draft extends View {
  init() {
    this.input = TextareaState.new();
    this.input.set_auto_grow(1, 8);
  }
  render() {
    return div().w(300).child(Textarea.new(this.input).min_h(40).max_h(220).text_size(36));
  }
}
"#,
            )
            .unwrap();
        let render_runtime = runtime.clone();
        let (_, context) = cx.add_window_view(move |window, cx| {
            let object = render_runtime.instantiate(&view_type, window, cx).unwrap();
            let view = cx.new(|_| ScriptView::new(render_runtime, object));
            crate::root::ShellRoot::new(view.into(), window, cx)
        });
        context.update(|window, cx| window.draw(cx).clear(cx));
        let input = runtime.entities().first_textarea().unwrap();
        let text = (0..12)
            .map(|i| format!("Line {i}"))
            .collect::<Vec<_>>()
            .join("\n");
        context.update(|window, cx| {
            input.update(cx, |state, cx| state.focus(window, cx));
            cx.write_to_clipboard(gpui::ClipboardItem::new_string(text.clone()));
        });
        context.simulate_keystrokes("ctrl-v");
        for _ in 0..3 {
            context.update(|window, cx| window.draw(cx).clear(cx));
        }
        context.update(|_, cx| {
            let state = input.read(cx);
            assert_eq!(state.cursor(), text.len());
            assert!(state.input_bounds().size.height <= gpui::px(220.));
            assert!(
                state.scroll_offset().y < gpui::px(0.),
                "{:?}",
                state.scroll_offset()
            );
            let (mut caret, _) = state.cursor_layout().unwrap();
            caret.origin.y += state.scroll_offset().y;
            assert!(caret.top() >= state.input_bounds().top());
            assert!(caret.bottom() <= state.input_bounds().bottom());
        });
        context.update(|window, cx| {
            input.update(cx, |state, cx| state.set_value("", window, cx));
        });
        for _ in 0..3 {
            context.update(|window, cx| window.draw(cx).clear(cx));
        }
        context.update(|_, cx| {
            let state = input.read(cx);
            assert_eq!(state.scroll_offset().y, gpui::px(0.));
            let (caret, line_height) = state.cursor_layout().unwrap();
            assert!(state.input_bounds().size.height <= line_height.max(gpui::px(40.)));
            assert!(caret.top() >= state.input_bounds().top());
            assert!(caret.bottom() <= state.input_bounds().bottom());
        });
    }

    #[gpui::test]
    fn selection_geometry_is_published_after_layout(cx: &mut TestAppContext) {
        cx.update(crate::init);
        let runtime = ShellRuntime::new_isolated().unwrap();
        cx.update(|cx| runtime.set_global(cx));
        let view_type = runtime
            .load_source(
                "selection-anchor",
                r#"
import { View, div } from "gpui-kit";
import { InputState, TextareaState, Textarea, Popup } from "gpui-base";
export default class Draft extends View {
  init() {
    this.status = InputState.new();
    this.input = TextareaState.new({value:"Poppy"});
    this.input.on("selection", (_, cx) => {
      this.status.set_value(JSON.stringify({anchor:this.input.selection_anchor()}));
      cx.notify();
    });
  }
  render() {
    return Popup.new("selection", Textarea.new(this.input).h(80)).anchor("bottom_left")
      .anchor_position(10, 60).content(div().w(20).h(20).child("B"));
  }
}
"#,
            )
            .unwrap();
        let render_runtime = runtime.clone();
        let (_, context) = cx.add_window_view(move |window, cx| {
            let object = render_runtime.instantiate(&view_type, window, cx).unwrap();
            let view = cx.new(|_| ScriptView::new(render_runtime, object));
            crate::root::ShellRoot::new(view.into(), window, cx)
        });
        context.update(|window, cx| window.draw(cx).clear(cx));
        let input = runtime.entities().first_textarea().unwrap();
        let events = Rc::new(std::cell::Cell::new(0));
        let count = events.clone();
        let _subscription = context.update(|window, cx| {
            input.update(cx, |state, cx| state.focus(window, cx));
            window.subscribe(
                &input,
                cx,
                move |state, event: &gpui_base::input::InputEvent, _, cx| {
                    if matches!(event, gpui_base::input::InputEvent::SelectionChange) {
                        if !state.read(cx).selected_range().is_empty() {
                            assert!(state.read(cx).selection_anchor().is_some());
                        }
                        count.set(count.get() + 1);
                    }
                },
            )
        });
        context.update(|window, cx| window.draw(cx).clear(cx));
        context.simulate_keystrokes("ctrl-a");
        context.update(|window, cx| window.draw(cx).clear(cx));
        assert!(events.get() > 0, "selection should notify after layout");
        let settled = events.get();
        for _ in 0..3 {
            context.update(|window, cx| window.draw(cx).clear(cx));
        }
        assert_eq!(events.get(), settled, "unchanged geometry must not loop");
        context.update(|window, cx| {
            assert_ne!(
                invoke_textarea(&input, "selection_anchor", &[], window, cx).unwrap(),
                Data::Null
            );
            let status = runtime.entities().first_input().unwrap();
            let value: serde_json::Value = serde_json::from_str(&status.read(cx).value()).unwrap();
            assert!(value["anchor"].is_object(), "{value}");
        });
        context.simulate_keystrokes("right");
        context.update(|window, cx| window.draw(cx).clear(cx));
        context.update(|window, cx| {
            assert_eq!(
                invoke_textarea(&input, "selection_anchor", &[], window, cx).unwrap(),
                Data::Null
            );
        });
        context.update(|window, cx| {
            input.update(cx, |state, cx| {
                state.set_value("Meadow Poppy\nClover", window, cx);
                state.set_selected_range(0..19, cx);
            });
            window.draw(cx).clear(cx);
        });
        let full = context.update(|_, cx| input.read(cx).selection_anchor().unwrap());
        context.update(|window, cx| {
            input.update(cx, |state, cx| state.set_selected_range(7..19, cx));
            window.draw(cx).clear(cx);
        });
        let partial = context.update(|_, cx| input.read(cx).selection_anchor().unwrap());
        assert_eq!(
            partial, full,
            "later lines determine the left edge of a multiline selection"
        );
        context.update(|window, cx| {
            input.update(cx, |state, cx| state.set_selected_range(7..12, cx));
            window.draw(cx).clear(cx);
        });
        let word = context.update(|_, cx| input.read(cx).selection_anchor().unwrap());
        assert!(word.x > partial.x);
        assert_eq!(word.y, partial.y);
    }

    #[gpui::test]
    fn batch_edits_preserve_mentions_and_reject_partial_changes(cx: &mut TestAppContext) {
        cx.update(crate::init);
        let runtime = ShellRuntime::new_isolated().unwrap();
        cx.update(|cx| runtime.set_global(cx));
        let view_type = runtime.load_source("batch-edits", r#"
import { View } from "gpui-kit";
import { TextareaState, Textarea } from "gpui-base";
export default class Draft extends View {
  init() {
    this.input = TextareaState.new({value:"🌻 Bob\n\nFern"});
    this.input.replace_range_with_token({start:3, end:6}, {id:"bob", text:"Bob"});
    let rejected = 0;
    for (const edits of [
      [{range:{start:4, end:5}, text:"X"}],
      [{range:{start:0, end:3}, text:"X"}, {range:{start:2, end:4}, text:"Y"}],
      [{range:{start:0, end:0}, text:"X"}, {range:{start:0, end:0}, text:"Y"}],
    ]) {
      try { this.input.apply_edits(edits, {start:0, end:0}); }
      catch (_) { rejected++; }
    }
    if (rejected !== 3 || this.input.value() !== "🌻 Bob\n\nFern" || this.input.tokens().length !== 1)
      throw new Error("invalid batch modified the input");
    this.input.set_selected_range({start:0, end:12});
    this.input.apply_edits([0, 6, 8, 12].map(at => ({range:{start:at, end:at}, text:"**"})),
      {start:0, end:20});
  }
  render() { return Textarea.new(this.input).h(120); }
}
"#).unwrap();
        let render_runtime = runtime.clone();
        let (_, context) = cx.add_window_view(move |window, cx| {
            let object = render_runtime.instantiate(&view_type, window, cx).unwrap();
            let view = cx.new(|_| ScriptView::new(render_runtime, object));
            crate::root::ShellRoot::new(view.into(), window, cx)
        });
        context.update(|window, cx| window.draw(cx).clear(cx));
        let input = runtime.entities().first_textarea().unwrap();
        context.update(|window, cx| {
            assert_eq!(input.read(cx).value().as_ref(), "**🌻 Bob**\n\n**Fern**");
            assert_eq!(input.read(cx).selected_range(), 0..22);
            assert_eq!(input.read(cx).tokens()[0].range(), 7..10);
            input.update(cx, |state, cx| state.focus(window, cx));
        });
        context.update(|window, cx| window.draw(cx).clear(cx));
        context.simulate_keystrokes("ctrl-z");
        context.update(|_, cx| {
            assert_eq!(input.read(cx).value().as_ref(), "🌻 Bob\n\nFern");
            assert_eq!(input.read(cx).selected_range(), 0..14);
            assert_eq!(input.read(cx).tokens()[0].range(), 5..8);
        });
        context.simulate_keystrokes("ctrl-y");
        context.update(|_, cx| {
            assert_eq!(input.read(cx).value().as_ref(), "**🌻 Bob**\n\n**Fern**");
            assert_eq!(input.read(cx).selected_range(), 0..22);
            assert_eq!(input.read(cx).tokens()[0].range(), 7..10);
        });
    }

    #[gpui::test]
    fn formatting_a_word_restores_the_original_caret_on_undo(cx: &mut TestAppContext) {
        cx.update(crate::init);
        let runtime = ShellRuntime::new_isolated().unwrap();
        cx.update(|cx| runtime.set_global(cx));
        let view_type = runtime
            .load_source(
                "format-word",
                r#"
import { View } from "gpui-kit";
import { TextareaState, Textarea } from "gpui-base";
export default class Draft extends View {
  init() {
    this.input = TextareaState.new({value:"🌻 maple Bob"});
    this.input.replace_range_with_token({start:9, end:12}, {id:"bob", text:"Bob"});
    this.input.set_selected_range({start:5, end:5});
    this.input.surround_selection("**", "**", false, {start:3, end:8});
  }
  render() { return Textarea.new(this.input).h(120); }
}
"#,
            )
            .unwrap();
        let render_runtime = runtime.clone();
        let (_, context) = cx.add_window_view(move |window, cx| {
            let object = render_runtime.instantiate(&view_type, window, cx).unwrap();
            let view = cx.new(|_| ScriptView::new(render_runtime, object));
            crate::root::ShellRoot::new(view.into(), window, cx)
        });
        context.update(|window, cx| window.draw(cx).clear(cx));
        let input = runtime.entities().first_textarea().unwrap();
        context.update(|window, cx| {
            let state = input.read(cx);
            assert_eq!(state.value().as_ref(), "🌻 **maple** Bob");
            assert_eq!(state.selected_range(), 9..9);
            assert_eq!(state.tokens()[0].range(), 15..18);
            input.update(cx, |state, cx| state.focus(window, cx));
        });
        context.update(|window, cx| window.draw(cx).clear(cx));
        context.simulate_keystrokes("ctrl-z");
        context.update(|_, cx| {
            let state = input.read(cx);
            assert_eq!(state.value().as_ref(), "🌻 maple Bob");
            assert_eq!(state.selected_range(), 7..7);
            assert_eq!(state.tokens()[0].range(), 11..14);
        });
        context.simulate_keystrokes("ctrl-y");
        context.update(|window, cx| {
            let text = input.read(cx).value();
            invoke_textarea(
                &input,
                "surround_selection",
                &[
                    Data::String("**".into()),
                    Data::String("**".into()),
                    Data::Boolean(true),
                    range_data(&text, 7..12),
                ],
                window,
                cx,
            )
            .unwrap();
            assert_eq!(input.read(cx).value().as_ref(), "🌻 maple Bob");
            assert_eq!(input.read(cx).selected_range(), 7..7);
        });
        context.simulate_keystrokes("ctrl-z");
        context.update(|_, cx| {
            assert_eq!(input.read(cx).value().as_ref(), "🌻 **maple** Bob");
            assert_eq!(input.read(cx).selected_range(), 9..9);
            assert_eq!(input.read(cx).tokens()[0].range(), 15..18);
        });
    }

    #[gpui::test]
    fn prefix_selected_lines_preserves_mentions_and_undo(cx: &mut TestAppContext) {
        cx.update(crate::init);
        let runtime = ShellRuntime::new_isolated().unwrap();
        cx.update(|cx| runtime.set_global(cx));
        let view_type = runtime
            .load_source(
                "prefix-lines",
                r#"
import { View } from "gpui-kit";
import { TextareaState, Textarea } from "gpui-base";
export default class Draft extends View {
  init() {
    this.input = TextareaState.new({value:"before 🌻\nBob after"});
    this.input.replace_range_with_token({start:10, end:13}, {id:"bob", text:"Bob"});
    this.input.set_selected_range({start:7, end:13});
    this.input.prefix_selected_lines("> ", "\n", "\n\n");
  }
  render() { return Textarea.new(this.input).h(120); }
}
"#,
            )
            .unwrap();
        let render_runtime = runtime.clone();
        let (_, context) = cx.add_window_view(move |window, cx| {
            let object = render_runtime.instantiate(&view_type, window, cx).unwrap();
            let view = cx.new(|_| ScriptView::new(render_runtime, object));
            crate::root::ShellRoot::new(view.into(), window, cx)
        });
        context.update(|window, cx| window.draw(cx).clear(cx));
        let input = runtime.entities().first_textarea().unwrap();
        context.update(|window, cx| {
            let state = input.read(cx);
            assert_eq!(state.value().as_ref(), "before \n> 🌻\n> Bob\n\n after");
            assert_eq!(state.selected_range(), 7..22);
            assert_eq!(state.tokens()[0].range(), 17..20);
            input.update(cx, |state, cx| state.focus(window, cx));
        });
        context.update(|window, cx| window.draw(cx).clear(cx));
        context.simulate_keystrokes("ctrl-z");
        context.update(|_, cx| {
            let state = input.read(cx);
            assert_eq!(state.value().as_ref(), "before 🌻\nBob after");
            assert_eq!(state.selected_range(), 7..15);
            assert_eq!(state.tokens()[0].range(), 12..15);
        });
        context.simulate_keystrokes("ctrl-y");
        context.update(|window, cx| {
            assert_eq!(
                input.read(cx).value().as_ref(),
                "before \n> 🌻\n> Bob\n\n after"
            );
            assert_eq!(input.read(cx).tokens()[0].range(), 17..20);
            input.update(cx, |state, cx| {
                state.set_value("🌻\n", window, cx);
                state.set_selected_range(0..5, cx);
                state
                    .prefix_selected_lines("> ", "", "\n", window, cx)
                    .unwrap();
            });
            assert_eq!(input.read(cx).value().as_ref(), "> 🌻\n> \n");
            assert_eq!(input.read(cx).selected_range(), 0..10);
        });
    }

    #[gpui::test]
    fn surround_selection_preserves_mentions_and_undo(cx: &mut TestAppContext) {
        cx.update(crate::init);
        let runtime = ShellRuntime::new_isolated().unwrap();
        cx.update(|cx| runtime.set_global(cx));
        let view_type = runtime
            .load_source(
                "format-selection",
                r#"
import { View } from "gpui-kit";
import { TextareaState, Textarea } from "gpui-base";
export default class Draft extends View {
  init() {
    this.input = TextareaState.new({value:"🌻 "});
    this.input.set_selected_range({start:3, end:3});
    this.input.replace_with_token({id:"bob", text:"Bob", label:"Bob"});
    this.input.set_selected_range({start:0, end:6});
    this.input.surround_selection("**", "**");
  }
  render() { return Textarea.new(this.input).h(120); }
}
"#,
            )
            .unwrap();
        let render_runtime = runtime.clone();
        let (_, context) = cx.add_window_view(move |window, cx| {
            let object = render_runtime.instantiate(&view_type, window, cx).unwrap();
            let view = cx.new(|_| ScriptView::new(render_runtime, object));
            crate::root::ShellRoot::new(view.into(), window, cx)
        });
        context.update(|window, cx| window.draw(cx).clear(cx));
        let input = runtime.entities().first_textarea().unwrap();
        context.update(|window, cx| {
            let state = input.read(cx);
            assert_eq!(state.value().as_ref(), "**🌻 Bob**");
            assert_eq!(state.selected_range(), 2..10);
            assert_eq!(state.tokens()[0].range(), 7..10);
            input.update(cx, |state, cx| state.focus(window, cx));
        });
        context.update(|window, cx| window.draw(cx).clear(cx));
        context.simulate_keystrokes("ctrl-z");
        context.update(|_, cx| {
            let state = input.read(cx);
            assert_eq!(state.value().as_ref(), "🌻 Bob");
            assert_eq!(state.selected_range(), 0..8);
            assert_eq!(state.tokens()[0].range(), 5..8);
        });
        context.simulate_keystrokes("ctrl-y");
        context.update(|window, cx| {
            assert_eq!(input.read(cx).value().as_ref(), "**🌻 Bob**");
            input.update(cx, |state, cx| state.set_selected_range(2..2, cx));
            invoke_textarea(
                &input,
                "surround_selection",
                &[Data::String("`".into()), Data::String("`".into())],
                window,
                cx,
            )
            .unwrap();
            let state = input.read(cx);
            assert_eq!(state.value().as_ref(), "**``🌻 Bob**");
            assert_eq!(state.selected_range(), 3..3);
            assert_eq!(state.tokens()[0].range(), 9..12);
        });
        context.simulate_keystrokes("ctrl-z");
        context.update(|_, cx| {
            assert_eq!(input.read(cx).value().as_ref(), "**🌻 Bob**");
            assert_eq!(input.read(cx).tokens()[0].range(), 7..10);
        });
        context.update(|window, cx| {
            input.update(cx, |state, cx| state.set_selected_range(2..10, cx));
            invoke_textarea(
                &input,
                "surround_selection",
                &[
                    Data::String("**".into()),
                    Data::String("**".into()),
                    Data::Boolean(true),
                ],
                window,
                cx,
            )
            .unwrap();
            assert_eq!(input.read(cx).value().as_ref(), "🌻 Bob");
            assert_eq!(input.read(cx).tokens()[0].range(), 5..8);
        });
        context.simulate_keystrokes("ctrl-z");
        context.update(|_, cx| {
            assert_eq!(input.read(cx).value().as_ref(), "**🌻 Bob**");
            assert_eq!(input.read(cx).selected_range(), 2..10);
            assert_eq!(input.read(cx).tokens()[0].range(), 7..10);
        });
    }
}

/// HERDR: the selection operations of a source editor, so scripts can format
/// the selection. Editors have no inline tokens.
pub(crate) const EDITOR_METHODS: &[(&str, bool)] = &[
    ("selected_range", true),
    ("set_selected_range", false),
    ("replace", false),
];
pub(crate) fn invoke_editor(
    entity: &Entity<EditorState>,
    name: &str,
    args: &[Data],
    window: &mut Window,
    cx: &mut App,
) -> Result<Data> {
    match (name, args) {
        ("selected_range", []) => {
            let state = entity.read(cx);
            Ok(range_data(&state.value(), state.selected_range()))
        }
        ("set_selected_range", [value]) => {
            let range = range(&entity.read(cx).value(), value)?;
            entity.update(cx, |state, cx| state.set_selected_range(range, cx));
            Ok(Data::Null)
        }
        ("replace", [text]) => {
            let text = string(text)?;
            entity.update(cx, |state, cx| state.replace(text, window, cx));
            Ok(Data::Null)
        }
        _ => bail!("invalid arguments for editor state operation `{name}`"),
    }
}

/// Script callbacks for one input's tokens, adapted to the native
/// `token` / `on_token_click` builders of any Input or Textarea element.
/// Hover uses the separate [`Self::with_hover`] / [`Self::apply_hover`] pair
/// so the original signatures keep compiling for existing callers.
pub struct InlineTokenCallbacks {
    renderer: Option<gpui_base::input::InlineTokenRenderer>,
    listener: Option<gpui_base::input::InlineTokenClickListener>,
    hover_listener: Option<gpui_base::input::InlineTokenHoverListener>,
}
impl InlineTokenCallbacks {
    /// Bind generation-scoped script callbacks to the text of `state`, whose
    /// UTF-16 offsets the payloads carry.
    pub fn new<M: gpui_base::input::InputModeKind>(
        state: &Entity<gpui_base::input::InputBaseState<M>>,
        renderer: Option<crate::ComponentElementCallback>,
        listener: Option<crate::ComponentCallback>,
    ) -> Self {
        use gpui::{IntoElement as _, ParentElement as _};
        let renderer = renderer.map(|renderer| {
            let state = state.clone();
            let render: gpui_base::input::InlineTokenRenderer =
                Rc::new(move |token, window, cx| {
                    let data = inline_token_context_data(token, state.read(cx).text());
                    match renderer.build_interactive_data_with(&[data], window, cx) {
                        Ok(Some(element)) => element,
                        result => {
                            if let Err(error) = result {
                                tracing::error!("inline token renderer failed: {error:#}");
                            }
                            gpui::div()
                                .child(token.token().label().clone())
                                .into_any_element()
                        }
                    }
                });
            render
        });
        let listener = listener.map(|listener| {
            let state = state.clone();
            let listen: gpui_base::input::InlineTokenClickListener =
                Rc::new(move |event, window, cx| {
                    let data = inline_token_click_data(event, state.read(cx).text());
                    if let Err(error) = listener.invoke_data_with(&[data], window, cx) {
                        tracing::error!("inline token activation failed: {error:#}");
                    }
                });
            listen
        });
        Self {
            renderer,
            listener,
            hover_listener: None,
        }
    }
    /// Bind a hover listener without changing [`Self::new`]. The closure keeps
    /// only a weak handle to the state: removing a script input that uses just
    /// `on_token_hover` must still release its state, and a missing entity is
    /// a normal lifecycle outcome.
    pub fn with_hover<M: gpui_base::input::InputModeKind>(
        mut self,
        state: &Entity<gpui_base::input::InputBaseState<M>>,
        hover_listener: Option<crate::ComponentCallback>,
    ) -> Self {
        self.hover_listener = hover_listener.map(|listener| {
            let weak = state.downgrade();
            let listen: gpui_base::input::InlineTokenHoverListener =
                Rc::new(move |event, window, cx| {
                    let Some(state) = weak.upgrade() else {
                        return;
                    };
                    let data = inline_token_hover_data(event, state.read(cx).text());
                    if let Err(error) = listener.invoke_data_with(&[data], window, cx) {
                        tracing::error!("inline token hover failed: {error:#}");
                    }
                });
            listen
        });
        self
    }
    /// Install the callbacks on an element through its own builders.
    pub fn apply<E>(
        &self,
        element: E,
        token: impl FnOnce(E, gpui_base::input::InlineTokenRenderer) -> E,
        on_token_click: impl FnOnce(E, gpui_base::input::InlineTokenClickListener) -> E,
    ) -> E {
        let element = match &self.renderer {
            Some(renderer) => token(element, renderer.clone()),
            None => element,
        };
        match &self.listener {
            Some(listener) => on_token_click(element, listener.clone()),
            None => element,
        }
    }
    /// Install the hover listener from [`Self::with_hover`] on an element
    /// through its own builder.
    pub fn apply_hover<E>(
        &self,
        element: E,
        on_token_hover: impl FnOnce(E, gpui_base::input::InlineTokenHoverListener) -> E,
    ) -> E {
        match &self.hover_listener {
            Some(listener) => on_token_hover(element, listener.clone()),
            None => element,
        }
    }
}
