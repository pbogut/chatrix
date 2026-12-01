// SPDX-License-Identifier: Apache-2.0

use std::collections::{BTreeMap, HashMap, HashSet};

use matrix_sdk_base::{
    event_cache::Event,
    linked_chunk::{ChunkContent, LinkedChunkId, Position},
};
use ruma::OwnedEventId;

use super::{Result, RoomEventCache};

impl RoomEventCache {
    /// Fetch the previous and next cached events for a page of search results.
    /// Out-of-band events and gaps have no known neighbour on the missing side.
    /// This does not paginate or load the whole room into memory.
    pub async fn cached_event_neighbours(
        &self,
        ids: Vec<OwnedEventId>,
    ) -> Result<BTreeMap<OwnedEventId, [Option<Event>; 2]>> {
        if ids.is_empty() {
            return Ok(BTreeMap::new());
        }
        let state = self.inner.state.read().await?;
        let room = LinkedChunkId::Room(self.room_id());
        let positions = state.store.filter_duplicated_events(room, ids).await?;
        if positions.is_empty() {
            return Ok(BTreeMap::new());
        }

        let chunks: HashMap<_, _> = state
            .store
            .load_all_chunks_metadata(room)
            .await?
            .into_iter()
            .map(|meta| (meta.identifier, meta))
            .collect();
        let mut neighbours = BTreeMap::new();
        let mut needed = HashSet::new();
        for (event, position) in positions {
            let Some(chunk) = chunks.get(&position.chunk_identifier()) else {
                continue;
            };
            let index = position.index();
            let before = if index > 0 {
                Some(Position::new(chunk.identifier, index - 1))
            } else {
                chunk.previous.and_then(|id| {
                    let last = chunks.get(&id)?.num_items.checked_sub(1)?;
                    Some(Position::new(id, last))
                })
            };
            let after = if index + 1 < chunk.num_items {
                Some(Position::new(chunk.identifier, index + 1))
            } else {
                chunk
                    .next
                    .filter(|id| chunks.get(id).is_some_and(|next| next.num_items > 0))
                    .map(|id| Position::new(id, 0))
            };
            let pair = [before, after];
            needed.extend(pair.iter().flatten().map(Position::chunk_identifier));
            neighbours.insert(event, pair);
        }

        // The store addresses each chunk by its successor, or as the last chunk.
        // Adjacent matches typically share a chunk. Read it only once per page.
        let mut contents = HashMap::new();
        for id in needed {
            let chunk = match chunks[&id].next {
                Some(next) => state.store.load_previous_chunk(room, next).await?,
                None => state.store.load_last_chunk(room).await?.0,
            };
            if let Some(chunk) = chunk
                && let ChunkContent::Items(events) = chunk.content
            {
                contents.insert(chunk.identifier, events);
            }
        }
        Ok(neighbours
            .into_iter()
            .map(|(event, positions)| {
                let events = positions.map(|p| {
                    let p = p?;
                    contents.get(&p.chunk_identifier())?.get(p.index()).cloned()
                });
                (event, events)
            })
            .collect())
    }
}
