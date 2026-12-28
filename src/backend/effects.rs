use matrix_sdk::ruma::events::room::message::{
    MessageType, RoomMessageEventContentWithoutRelation,
};

struct Effect {
    name: &'static str,
    msgtype: &'static str,
    fallback: &'static str,
    emoji: &'static [&'static str],
}

const EFFECTS: &[Effect] = &[
    Effect {
        name: "confetti",
        msgtype: "nic.custom.confetti",
        fallback: "sends confetti 🎉",
        emoji: &["🎉", "🎊"],
    },
    Effect {
        name: "fireworks",
        msgtype: "nic.custom.fireworks",
        fallback: "sends fireworks 🎆",
        emoji: &["🎆"],
    },
    Effect {
        name: "rainfall",
        msgtype: "io.element.effect.rainfall",
        fallback: "sends rainfall 🌧️",
        emoji: &["🌧️", "⛈️", "🌦️"],
    },
    Effect {
        name: "snowfall",
        msgtype: "io.element.effect.snowfall",
        fallback: "sends snowfall ❄",
        emoji: &["❄", "🌨"],
    },
    Effect {
        name: "spaceinvaders",
        msgtype: "io.element.effects.space_invaders",
        fallback: "sends space invaders 👾",
        emoji: &["👾", "🌌"],
    },
    Effect {
        name: "hearts",
        msgtype: "io.element.effect.hearts",
        fallback: "sends hearts 💝",
        emoji: &["💝"],
    },
];

/// Keep custom events in the subscription so the developer switch can reveal
/// them without rebuilding a timeline. Effects keep their normal text row.
pub(super) fn timeline_event(
    event: &matrix_sdk::ruma::events::AnySyncTimelineEvent,
    rules: &matrix_sdk::ruma::room_version_rules::RoomVersionRules,
) -> bool {
    use matrix_sdk::ruma::events::{
        AnySyncMessageLikeEvent, AnySyncTimelineEvent, SyncMessageLikeEvent, TimelineEventType,
        room::message::Relation,
    };
    matrix_sdk_ui::timeline::default_event_filter(event, rules)
        || matches!(event, AnySyncTimelineEvent::MessageLike(_) if matches!(event.event_type(), TimelineEventType::_Custom(_)))
        || matches!(
            event,
            AnySyncTimelineEvent::MessageLike(AnySyncMessageLikeEvent::RoomMessage(SyncMessageLikeEvent::Original(ev)))
                if !matches!(ev.content.relates_to, Some(Relation::Replacement(_)))
                    && matches!(ev.content.msgtype, MessageType::_Custom(_))
        )
}

pub(crate) fn is_effect(msgtype: &str) -> bool {
    EFFECTS.iter().any(|effect| effect.msgtype == msgtype)
}

pub(super) fn command(
    name: &str,
    body: &str,
) -> Option<serde_json::Result<RoomMessageEventContentWithoutRelation>> {
    let effect = EFFECTS.iter().find(|e| e.name == name)?;
    Some(if body.is_empty() {
        Ok(RoomMessageEventContentWithoutRelation::emote_plain(
            effect.fallback,
        ))
    } else {
        MessageType::new(effect.msgtype, body.into(), Default::default())
            .map(RoomMessageEventContentWithoutRelation::new)
    })
}

#[test]
fn effect_arguments_keep_only_explicit_mentions() {
    use crate::mentions::{apply, intentional_room, markup};
    use matrix_sdk::ruma::user_id;
    use serde_json::json;

    let sender = user_id!("@alice:test");
    let bob = user_id!("@bob:test");
    let link = markup(bob);
    let silent = format!(
        r"@room {bob} \{link} `{link}` [someone](<{}>) https://matrix.to/#/{bob}",
        bob.matrix_to_uri()
    );
    for effect in EFFECTS {
        let prefix = format!("/{} ", effect.name);
        for (arg, body, selected, expected) in [
            (link.clone(), bob.to_string(), false, json!({"user_ids":[bob]})),
            ("@room".into(), "@room".into(), true, json!({"room":true})),
            (format!("🍃 {link} {link} {} @room", markup(sender)),
             format!("🍃 {bob} {bob} {sender} @room"), true, json!({"room":true,"user_ids":[bob]})),
            (format!("{link} @room"), format!("{bob} @room"), false, json!({"user_ids":[bob]})),
            (silent.clone(), silent.clone(), false, json!({})),
        ] {
            let draft = format!("{prefix}{arg}");
            let tokens = if selected {
                vec![draft.strip_suffix("@room").unwrap().encode_utf16().count()]
            } else {
                vec![]
            };
            let mut content = command(effect.name, &arg).unwrap().unwrap();
            let notify = intentional_room(&draft, content.msgtype.body(), &tokens);
            apply(&mut content, sender, notify, &draft);
            assert_eq!(json!(content), json!({
                "msgtype":effect.msgtype, "body":body, "m.mentions":expected
            }), "{draft}");
        }
        assert!(super::messages::composer_action(&format!("{prefix}{link}"), true, true, None).is_err());
    }
}

pub(super) struct Active {
    event: String,
    names: Vec<&'static str>,
}

impl super::Backend {
    pub(super) fn receive_effect(
        &self,
        device: &str,
        room: &matrix_sdk::Room,
        message: &matrix_sdk::ruma::events::room::message::OriginalSyncRoomMessageEvent,
    ) {
        use matrix_sdk::ruma::events::room::message::Relation;
        if matches!(
            message.content.relates_to,
            Some(Relation::Thread(_) | Relation::Replacement(_))
        ) {
            return;
        }
        let age = matrix_sdk::ruma::MilliSecondsSinceUnixEpoch::now()
            .get()
            .saturating_sub(message.origin_server_ts.get());
        if u64::from(age) > 48 * 60 * 60 * 1000 {
            return;
        }
        let kind = message.content.msgtype();
        let body = message.content.body();
        let names: Vec<_> = EFFECTS
            .iter()
            .filter(|e| kind == e.msgtype || e.emoji.iter().any(|emoji| body.contains(emoji)))
            .map(|e| e.name)
            .collect();
        if names.is_empty() {
            return;
        }
        let event = message.event_id.to_string();
        {
            let mut s = self.state.write().unwrap();
            if s.device != device
                || s.selection.room != room.room_id().as_str()
                || s.connection != "online"
                || s.navigation.historical
                || !s.show_chat_effects()
                || s.hidden_by_policy(&s.selection.room, message.sender.as_str(), Some(&event))
            {
                return;
            }
            if s.window_settings.debug_animation == Some(true) {
                tracing::debug!(target:"chatrix::debug", "animation: started {} chat effects", names.len());
            }
            s.room_effect = Some(Active {
                event: event.clone(),
                names,
            });
        }
        let _ = self.wake.try_send(());
        let handle = self.clone();
        tokio::spawn(async move {
            tokio::time::sleep(std::time::Duration::from_secs(4)).await;
            handle.edit(|s| {
                if s.room_effect
                    .as_ref()
                    .is_some_and(|active| active.event == event)
                {
                    if s.window_settings.debug_animation == Some(true) {
                        tracing::debug!(target:"chatrix::debug", "animation: finished chat effects");
                    }
                    s.room_effect = None;
                }
            });
        });
    }
}

impl super::State {
    pub fn show_chat_effects(&self) -> bool {
        !self.reduced_motion && self.timeline_filter().show_chat_effects.unwrap_or(true)
    }
    pub fn effect_names(&self) -> &[&'static str] {
        self.room_effect
            .as_ref()
            .filter(|_| self.show_chat_effects())
            .map(|e| e.names.as_slice())
            .unwrap_or_default()
    }
}

#[cfg(target_os = "linux")]
pub(super) async fn watch_reduced_motion(backend: super::Backend) -> anyhow::Result<()> {
    use ashpd::desktop::settings::{ReducedMotion, Settings};
    use futures_util::StreamExt;
    let settings = Settings::new().await?;
    let mut changes = settings.receive_reduced_motion_changed().await?;
    let apply = |preference| {
        backend.edit(|s| {
            s.reduced_motion = preference == ReducedMotion::ReducedMotion;
            if s.reduced_motion {
                s.room_effect = None;
            }
        })
    };
    if let Ok(preference) = settings.reduced_motion().await {
        apply(preference);
    }
    while let Some(preference) = changes.next().await {
        apply(preference);
    }
    Ok(())
}
