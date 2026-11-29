# Chatrix

Chatrix is a planned Matrix desktop client written in Rust with GPUI. It will open with a familiar layout: spaces on the far left, a room list beside them, the conversation in the middle, and an optional member list on the right.

Each panel will ship as a JavaScript mod. To change how rooms are grouped, for example, you can copy the room-list mod, edit its JavaScript, and select your copy in a JSON layout. The timeline and composer will keep working because they follow the selected room, regardless of which mod selected it. Personal mods will use the same API as the shipped ones and reload without recompiling Rust.

The design takes its mod runtime and layout model from [Herdr](https://github.com/herdrdev/herdr-app). Mods describe native GPUI elements. Underneath, the [Matrix Rust SDK](https://github.com/matrix-org/matrix-rust-sdk) will handle sync, message delivery, and encryption. The app will own sign-in, pairing, verification, recovery, and settings.

There is no runnable client yet. The [roadmap](todo.md) starts with one encrypted conversation and a room-list mod you can replace while chatting.
