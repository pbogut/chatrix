`matrix-sdk` and `../matrix-sdk-search` use the published 0.20.0 sources
from [matrix-rust-sdk at bc1c5da](https://github.com/matrix-org/matrix-rust-sdk/tree/bc1c5da3fbd63c4e9eaa8679bb60c36a8ec58c3b).
Both crates are licensed under Apache-2.0.

Chatrix names each search index directory `room-` followed by the SHA-256
digest of the Matrix room ID. The index builder, lookup and cleanup all use
this format. Chatrix versions before this change used only in-memory indexes.
