`matrix-sdk` and `../matrix-sdk-search` use the published 0.20.0 sources
from [matrix-rust-sdk at bc1c5da](https://github.com/matrix-org/matrix-rust-sdk/tree/bc1c5da3fbd63c4e9eaa8679bb60c36a8ec58c3b).
Both crates are licensed under Apache-2.0.

Chatrix names each search index directory `room-` followed by the SHA-256
digest of the Matrix room ID. The index builder, lookup and cleanup all use
this format. Chatrix versions before this change used only in-memory indexes.
`SearchIndexStoreKind::Disabled` skips event parsing and index creation when
the user turns off local search. The event cache still stores room history.

The desktop history crawler pauses between pages and reports its current room.
The search settings read the live document count from each room's Tantivy reader.
`RoomEventCache::cached_event_neighbours` reads a search result's context
from stored timeline chunks. It does not fetch events across a gap.
`Room::cached_push_context` lets search evaluate highlights using local push
rules without looking up thread subscriptions on the homeserver.

The event cache accepts an unthreaded receipt on a thread reply as the
room's read position. With thread support enabled, replies still count only
in the thread. Sending a reply does not implicitly mark the room as read.
For local unread counts, `EventCache::apply_unthreaded_receipts` applies
the account's unthreaded receipt to the last cached event in each tracked
thread through that position in stored room order. This also covers indirect
relations such as poll ends. It keeps these positions out of the receipts
broadcast to timelines and reports missing targets for retry after pagination.

The room API also stores a device-local recipient override for each room.
Outgoing Megolm sessions and history shared on invitation both use the room's
choice, falling back to the client's configured recipient strategy.
`Room::invite_user_by_id_with_reason` uses the same history sharing and member
refresh as `invite_user_by_id`, and accepts an optional invitation reason.
`Room::invite_user_by_id_with_config` lets People disable automatic retries of
the invitation POST. A manual retry checks the current join request again.
`RequestConfig::disable_retry_after_refresh` keeps token renewal enabled but
prevents the SDK from replaying a decision after renewal.
`Client::join_room_by_id_with_config` lets Advanced disable retries for a
replacement join. Each attempt checks the original room's tombstone first.
`Room::leave_only_this_room` uses the SDK's single membership change and
invitation cleanup without following predecessors outside the reviewed list.
It checks the expected membership before sending once. A changed membership
or a forbidden response for a joined room stops the batch.
When cancellation races delivery, the SDK promotes the dependent redaction
to a high-priority queued redaction. The request keeps its transaction ID.
Leave checks can detect it and offer recovery if the redaction fails.
The worker skips and removes a file upload with no remaining media event
under the queue lock. A cancelled attachment cannot block later sends.
`RoomSendQueue::failed_send` returns the blocking failure and an opaque
review token. The token covers the failed request, its upload dependencies
and a room-local nonce that changes on retry, edit or a new failure.
`RoomSendQueue::discard_failed` checks the token and removes the failed
request under the same lock used for retry and delivery. It never schedules
a redaction. Explicit cancellation still uses `SendHandle::abort`.

Client discovery keeps the homeserver's `io.element.e2ee` policy, falling
back to `im.vector.riot.e2ee`. The cache survives a restart by homeserver URL.
