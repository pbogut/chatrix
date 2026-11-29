# Working on Chatrix

Read [README.md](README.md) for the goal and [todo.md](todo.md) for the implementation order.

## Keep the chat UI replaceable

- Ship spaces, rooms, the room header, timeline, composer, and members as ordinary JS mods. Give shipped and personal chat mods the same documented `chatrix` API. If a shipped panel needs a new SDK operation, expose it through that API and update its declarations.
- Let the JSON layout choose and arrange mods by name. Keep the selected space and room in window state, so installing a different sidebar doesn't require changing the timeline or composer.
- Keep sync, session storage, encryption keys, and pending sends in Rust. Mods consume room and timeline updates and request actions. Reloading a mod must not restart sync or resend a message.
- Keep credentials, recovery secrets, and device-trust confirmation in app-owned flows. Mods can open those flows. Avoid carrying over Herdr's unrestricted shell, filesystem, and network grants as defaults for chat mods.

## Reference checkouts

- Herdr: `/storage/projects/github.com/herdrdev/herdr-app/master`. Start with `crates/herdr-shell/` for JS rendering, `src/mods.rs` for host modules and shipped-mod updates, and `src/layout.rs` for layout blocks. Agent management and terminal rendering belong to Herdr.
- Element Web: `/storage/projects/github.com/element-hq/element-web/develop`. Use `apps/web/src/components/structures/LoggedInView.tsx` and `RoomView.tsx` in the same directory as references for layout and room navigation. Implement the Chatrix panels in GPUI mods.
