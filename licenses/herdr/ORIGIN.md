The shell in `crates/herdr-shell/` and the patched crates in `vendor/` are
copied from [herdrdev/herdr-app at b438da6c574f4c8304bcec6bb44effa84fa67d3c](https://github.com/herdrdev/herdr-app/tree/b438da6c574f4c8304bcec6bb44effa84fa67d3c).
This directory preserves Herdr's license and upstream third-party notices.
Chatrix does not include its Ghostty bindings or terminal backend.

The local shell extends the measured JS `list()` with `followTail` and
`firstIndex`. The timeline uses these options to follow new messages at the
bottom and keep the reader's place when inserting older messages above it.
