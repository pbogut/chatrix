use std::collections::{BTreeMap, HashSet};

use anyhow::{ensure, Result};

use super::{Actor, Room};

/// Keep the synced room order for ordinary roots. For a detached cycle, start
/// at the lowest room ID that isn't already reachable from another root.
pub(super) fn roots(rooms: &[Room]) -> Vec<&str> {
    let spaces: BTreeMap<_, _> = rooms
        .iter()
        .filter(|r| r.space)
        .map(|r| (r.id.as_str(), r))
        .collect();
    let children: HashSet<_> = spaces
        .values()
        .flat_map(|r| r.children.iter().map(String::as_str))
        .collect();
    let ordinary = rooms
        .iter()
        .filter(|r| r.space && !children.contains(r.id.as_str()))
        .map(|r| r.id.as_str());
    let mut reached = HashSet::new();
    let mut roots = Vec::new();
    for candidate in ordinary.chain(spaces.keys().copied()) {
        if reached.contains(candidate) {
            continue;
        }
        roots.push(candidate);
        let mut stack = vec![candidate];
        while let Some(id) = stack.pop() {
            if reached.insert(id) {
                stack.extend(
                    spaces[id]
                        .children
                        .iter()
                        .map(String::as_str)
                        .filter(|child| spaces.contains_key(child)),
                );
            }
        }
    }
    roots
}

impl Actor {
    pub(super) fn set_space_branch_expanded(
        &self,
        path: Vec<String>,
        expanded: bool,
    ) -> Result<()> {
        let mut state = self.handle.state.write().unwrap();
        let root = path
            .first()
            .filter(|id| roots(&state.rooms).contains(&id.as_str()));
        ensure!(root.is_some(), "unknown root space");
        let mut visited = HashSet::new();
        let mut parent: Option<&Room> = None;
        for id in &path {
            ensure!(
                visited.insert(id) && parent.is_none_or(|r| r.children.contains(id)),
                "space hierarchy changed"
            );
            parent = state.rooms.iter().find(|r| r.space && r.id == *id);
            ensure!(parent.is_some(), "unknown space");
        }
        let mut selection = state.selection.clone();
        if expanded == (path.len() > 1) {
            selection.space_tree_overrides.remove(&path);
        } else {
            selection.space_tree_overrides.insert(path);
        }
        let file = self
            .account
            .as_ref()
            .unwrap()
            .directory
            .join("selection.json");
        crate::config::write_file(&file, &serde_json::to_vec(&selection)?)?;
        state.selection = selection;
        if expanded {
            state.space_rail_expanded = true;
        }
        let _ = self.handle.wake.try_send(());
        Ok(())
    }
}
