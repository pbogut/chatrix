use html5ever::tree_builder::{AppendNode, AppendText, TreeSink};
use matrix_sdk::ruma::{
    html::{Html, NodeRef},
    matrix_uri::MatrixId,
};
use serde_json::{json, Value};

use super::{navigation::parse_link, State};
use crate::media::Media;

fn label_text(node: &NodeRef, label: &mut String) {
    if let Some(text) = node.as_text() {
        label.push_str(&text.borrow());
    } else {
        for child in node.children() {
            label_text(&child, label);
        }
    }
}

impl State {
    /// Add inline thumbnails to visible Matrix links. A custom label on an event
    /// permalink stays a plain link, as it does in Element.
    pub fn mention_images(&self, source: &str, show_avatars: bool, media: &Media) -> Value {
        let html = Html::parse(source);
        html.sanitize();
        let mut assets = Vec::new();
        let mut pending: Vec<_> = html.children().collect();
        while let Some(node) = pending.pop() {
            let Some(element) = node.as_element() else {
                continue;
            };
            match element.name.local.as_ref() {
                "pre" | "code" => continue,
                "a" => {}
                _ => {
                    pending.extend(node.children());
                    continue;
                }
            }
            let attrs = element.attrs.borrow();
            let Some(href) = attrs.iter().find(|a| a.name.local.as_ref() == "href") else {
                continue;
            };
            let Ok((target, _)) = parse_link(&href.value) else {
                continue;
            };
            let room_by_address = |address: &str| {
                self.rooms
                    .iter()
                    .find(|r| r.id == address || r.canonical_alias.as_deref() == Some(address))
            };
            let mut unresolved_event = false;
            let picture = match target {
                MatrixId::User(id) => self
                    .members
                    .iter()
                    .map(|member| &member.person)
                    .find(|m| m.id == id.as_str())
                    .and_then(|m| m.avatar.as_deref()),
                MatrixId::Room(id) => {
                    room_by_address(id.as_str()).and_then(|r| r.avatar.as_deref())
                }
                MatrixId::RoomAlias(id) => {
                    room_by_address(id.as_str()).and_then(|r| r.avatar.as_deref())
                }
                MatrixId::Event(address, event) => {
                    let mut label = String::new();
                    label_text(&node, &mut label);
                    if label != href.value.as_ref() {
                        continue;
                    }
                    let room = room_by_address(address.as_str());
                    let (label, avatar) = if room.is_some_and(|r| r.id == self.selection.room) {
                        if let Some(row) = self.media_row(&self.selection.room, event.as_str()) {
                            let name = self
                                .contacts
                                .get(&row.sender)
                                .map(String::as_str)
                                .or_else(|| (!row.name.is_empty()).then_some(row.name.as_str()))
                                .unwrap_or(&row.sender);
                            (format!("Message from {name}"), row.avatar.as_deref())
                        } else {
                            unresolved_event = true;
                            ("Message".to_owned(), None)
                        }
                    } else {
                        let name = room.map_or(address.as_str(), |r| r.name.as_str());
                        (
                            format!("Message in {name}"),
                            room.and_then(|r| r.avatar.as_deref()),
                        )
                    };
                    while let Some(child) = node.first_child() {
                        html.remove_from_parent(&child);
                    }
                    html.append(&node, AppendText(label.into()));
                    avatar
                }
                _ => None,
            };
            let asset = if unresolved_event {
                Some("shipped/icons/permalink.svg".to_owned())
            } else if show_avatars {
                picture.and_then(|id| media.avatar_thumbnail(id, 16))
            } else {
                None
            };
            let Some(asset) = asset else {
                continue;
            };
            // Only our icon and session thumbnail handles may become embedded images.
            let img = Html::parse(&format!(
                r#"<img src="{asset}" width="16" height="16" alt="">"#
            ));
            if let (Some(image), Some(label)) = (img.first_child(), node.first_child()) {
                html.append_before_sibling(&label, AppendNode(image));
                assets.push(asset);
            }
        }
        json!({"html":html.to_string(), "assets":assets})
    }
}
