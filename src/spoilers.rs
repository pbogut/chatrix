use html5ever::tree_builder::{AppendText, TreeSink};
use matrix_sdk::ruma::html::{Html, NodeRef};
use serde_json::{Value, json};

/// Keep the surrounding formatting. Remove the whole hidden subtree, including
/// images and links, so it cannot be selected or activated before reveal.
fn masked(source: &str, revealed: &[String]) -> (Html, Vec<Value>) {
    let html = Html::parse(source);
    html.sanitize();
    let mut controls = Vec::new();
    fn visit(
        html: &Html,
        node: NodeRef,
        path: String,
        revealed: &[String],
        controls: &mut Vec<Value>,
    ) {
        let Some(element) = node.as_element() else {
            return;
        };
        if element.name.local.as_ref() == "span"
            && let Some(reason) = element
                .attrs
                .borrow()
                .iter()
                .find(|attribute| attribute.name.local.as_ref() == "data-mx-spoiler")
                .map(|attribute| attribute.value.to_string())
        {
            let visible = revealed.contains(&path);
            controls.push(json!({"key":path,"reason":reason,"visible":visible}));
            if !visible {
                for child in node.children() {
                    html.remove_from_parent(&child);
                }
                html.append(&node, AppendText("[Spoiler]".into()));
                return;
            }
        }
        for (index, child) in node.children().enumerate() {
            visit(html, child, format!("{path}.{index}"), revealed, controls);
        }
    }
    for (index, node) in html.children().enumerate() {
        visit(&html, node, index.to_string(), revealed, &mut controls);
    }
    (html, controls)
}

pub fn render(source: &str, revealed: &[String]) -> Value {
    let (html, controls) = masked(source, revealed);
    json!({"html":html.to_string(), "controls":controls})
}

pub fn preview(content: &Value, fallback: &str) -> String {
    let plain = content["body"].as_str().unwrap_or(fallback);
    if content["format"] != "org.matrix.custom.html" {
        return plain.to_owned();
    }
    let Some(source) = content["formatted_body"]
        .as_str()
        .filter(|s| s.to_ascii_lowercase().contains("data-mx-spoiler"))
    else {
        return plain.to_owned();
    };
    let (html, controls) = masked(source, &[]);
    if controls.is_empty() {
        return plain.to_owned();
    }
    fn append(node: NodeRef, text: &mut String) {
        if let Some(value) = node.as_text() {
            text.push_str(&value.borrow());
        } else {
            for child in node.children() {
                append(child, text);
            }
            if node
                .as_element()
                .is_some_and(|e| matches!(e.name.local.as_ref(), "br" | "p" | "div" | "li"))
            {
                text.push(' ');
            }
        }
    }
    let mut text = String::new();
    for node in html.children() {
        append(node, &mut text);
    }
    text.trim_end().to_owned()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn nested_and_adjacent_spoilers_reveal_independently() {
        let source = r#"<b>Before</b><span data-mx-spoiler="Plot">Iris <span data-mx-spoiler>Fern</span></span><span data-mx-spoiler>Rose</span>"#;
        let hidden = render(source, &[]);
        let html = hidden["html"].as_str().unwrap();
        assert!(html.contains("<b>Before</b>"));
        assert!(
            !["Iris", "Fern", "Rose"]
                .iter()
                .any(|word| html.contains(word))
        );
        let outer = hidden["controls"][0]["key"].as_str().unwrap().to_owned();
        let shown = render(source, &[outer]);
        let html = shown["html"].as_str().unwrap();
        assert!(html.contains("Iris"));
        assert!(!html.contains("Fern") && !html.contains("Rose"));
        assert_eq!(hidden["controls"][1]["key"], shown["controls"][2]["key"]);
    }
}
