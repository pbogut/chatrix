use std::collections::BTreeSet;

use matrix_sdk::ruma::push::{NewPatternedPushRule, PatternedPushRule};

use super::*;

// Element edits the highest priority family of compatible content rules. Leave
// other clients' patterns, actions and ordering alone.
fn keyword_group(rules: &Ruleset) -> Vec<&PatternedPushRule> {
    let mut groups: [Vec<_>; 4] = Default::default();
    for rule in &rules.content {
        if rule.default || rule.rule_id.starts_with('.') {
            continue;
        }
        let index = match (Delivery::from_actions(&rule.actions), rule.enabled) {
            (Some(HighlightSound), true) => 0,
            (Some(HighlightSound), false) => 1,
            (Some(Notify), true) => 2,
            (Some(Notify), false) => 3,
            _ => continue,
        };
        groups[index].push(rule);
    }
    groups
        .into_iter()
        .find(|g| !g.is_empty())
        .unwrap_or_default()
}

pub(crate) fn keyword_settings(rules: &Ruleset) -> Value {
    let group = keyword_group(rules);
    let mode = match group.first() {
        Some(r) if !r.enabled => "Off",
        Some(r) if r.actions.iter().any(Action::is_highlight) => "Noisy",
        _ => "On",
    };
    let words: BTreeSet<_> = group.iter().map(|r| &r.pattern).collect();
    json!({"mode":mode, "words":words})
}

pub(in crate::backend) async fn edit_keywords(
    client: &Client,
    action: &str,
    value: &str,
) -> Result<()> {
    let rules = client
        .send(get_pushrules_all::v3::Request::new())
        .await?
        .global;
    let group = keyword_group(&rules);
    let word = value.trim();
    match action {
        "add" => {
            ensure!(!word.is_empty(), "enter a keyword");
            if group.iter().any(|r| r.pattern == word) {
                return Ok(());
            }
            let id = if word.starts_with('.')
                || word.contains(['/', '\\'])
                || rules.content.contains(word)
            {
                matrix_sdk::ruma::TransactionId::new().to_string()
            } else {
                word.to_owned()
            };
            let first = group.first();
            let actions = first
                .map(|r| r.actions.clone())
                .unwrap_or_else(|| Notify.actions());
            let enabled = first.is_none_or(|r| r.enabled);
            let new_rule = NewPatternedPushRule::new(id.clone(), word.into(), actions.clone());
            client
                .send(set_pushrule::v3::Request::new(NewPushRule::Content(
                    new_rule,
                )))
                .await?;
            if !enabled {
                client
                    .send(set_pushrule_enabled::v3::Request::disable(
                        RuleKind::Content,
                        id,
                    ))
                    .await?;
            }
        }
        "remove" => {
            for rule in group {
                if rule.pattern == word {
                    client
                        .send(delete_pushrule::v3::Request::new(
                            RuleKind::Content,
                            rule.rule_id.clone(),
                        ))
                        .await?;
                }
            }
        }
        "mode" => {
            ensure!(!group.is_empty(), "add a keyword first");
            let delivery = match value {
                "Off" => Disabled,
                "On" => Notify,
                "Noisy" => HighlightSound,
                _ => bail!("unknown keyword notification level"),
            };
            for rule in group {
                let id = rule.rule_id.clone();
                if delivery != Disabled && Delivery::from_actions(&rule.actions) != Some(delivery) {
                    client
                        .send(set_pushrule_actions::v3::Request::new(
                            RuleKind::Content,
                            id.clone(),
                            delivery.actions(),
                        ))
                        .await?;
                }
                if rule.enabled != (delivery != Disabled) {
                    client
                        .send(set_pushrule_enabled::v3::Request::new(
                            RuleKind::Content,
                            id,
                            delivery != Disabled,
                        ))
                        .await?;
                }
            }
        }
        _ => bail!("unknown keyword action"),
    }
    Ok(())
}
