"""Hold version reads, upgrades and sync independently on the real desktops."""
import json
from threading import Event
from urllib.parse import quote, unquote

from room_loading_journey import matrix_proxy


class AdvancedProxy:
    def __init__(self, desktop, server):
        self.posts = []
        self.links = []
        self.join_target = None
        self.join_attempts = []
        self.sync, self.read, self.write = Event(), Event(), Event()
        self.reading, self.replied = Event(), Event()
        for gate in self.sync, self.read, self.write:
            gate.set()
            desktop.cleanup.callback(gate.set)

        def intercept(path, body):
            if self.join_target:
                if path.rstrip("/").endswith("/state/m.room.tombstone"):
                    self.join_attempts.append("check")
                if unquote(path).endswith("/rooms/" + self.join_target + "/join"):
                    self.join_attempts.append("join")
                    if self.join_attempts.count("join") == 1:
                        return 429, {"errcode": "M_LIMIT_EXCEEDED", "error": "Retry later", "retry_after_ms": 10}
            if "/state/m.space.child/" in path and body:
                self.links.append((unquote(path.split("/")[-1]), bool(json.loads(body).get("via"))))
                if len(self.links) == 2:
                    return 403, {"errcode": "M_FORBIDDEN", "error": "Unlink failed"}
            if path.endswith("/upgrade"):
                self.posts.append((unquote(path.split("/")[-2]), json.loads(body)["new_version"]))
                assert self.write.wait(45)
            if path.rstrip("/").endswith("/state/m.room.tombstone") and not self.read.is_set():
                self.reading.set()
                assert self.read.wait(45)
                self.replied.set()
                return 403, {"errcode": "M_FORBIDDEN", "error": "Old version request"}

        def hold_sync(_):
            assert self.sync.wait(60)

        desktop.login(server=matrix_proxy(server, desktop.cleanup, intercept, edit_sync=hold_sync))

    def permissions(self, app, room, target, request, state, until):
        self.read.clear()
        app.press_button("Refresh information")
        assert self.reading.wait(10)
        app.press_button("General")
        app.button_bounds("Room addresses")
        app.press_button("Advanced")
        app.button_bounds("Copy ID")
        self.read.set()
        assert self.replied.wait(5)

        route = "rooms/" + quote(room, safe="") + "/state/m.room.power_levels"
        levels = state(room, "m.room.power_levels")
        granted = {**levels, "events": {**levels["events"], "m.room.tombstone": 0}}
        confirm = "Confirm upgrade to " + target
        for delayed in (False, True):
            if delayed:
                self.sync.clear()
            request(route, granted, "PUT")
            if delayed:
                app.press_button("Refresh information")
            app.press_button("Upgrade")
            app.button_bounds(confirm)
            assert not json.loads(app.accessible_controls("--status")), "stale Advanced error"
            request(route, levels, "PUT")
            if delayed:
                app.press_button(confirm)
                until("server preflight rejected the stale review", lambda: "cannot be upgraded" in app.accessible_controls("--status"))
                self.sync.set()
            until("revoked upgrade removed", lambda: {confirm, "Upgrade"}.isdisjoint(json.loads(app.accessible_controls())))
            assert not self.posts
        print("PASS: a late 403 stayed out of reopened Advanced. Revoking power during review and before sync sent no upgrade.", flush=True)

    def confirm(self, app, room, target, until):
        self.write.clear()
        app.focus_button("Confirm upgrade to " + target)
        app.xdo("key", "Return")
        until("upgrade started", lambda: self.posts)
        app.xdo("key", "Return", "Escape")
        x, y, w, h = app.button_bounds("General")
        app.xdo("mousemove", "--window", app.window, x + w//2, y + h//2, "click", 1)
        assert [n for n, active, *_ in json.loads(app.accessible_controls("--tabs")) if active] == ["Advanced"]
        self.write.set()
        app.button_bounds("Open replacement")
        assert self.posts == [(room, target)]

    def retry_links(self, app, old, new, until):
        assert self.links == [(new, True), (old, False)], self.links
        app.press_button("Update space links")
        until("retried unlink", lambda: "Space links updated" in app.accessible_controls("--status"))
        assert self.links == [(new, True), (old, False), (old, False)] and len(self.posts) == 1
        print("PASS: retry after a refused unlink only removed the old child. One upgrade and one replacement link.", flush=True)

    def replacement(self, app, old, new, until):
        app.press_button("Refresh information")
        app.button_bounds("Open replacement")
        assert app.selected() == old and not self.posts
        assert "Upgrade" not in json.loads(app.accessible_controls())
        self.sync.set()
        self.join_target = new
        app.press_button("Open replacement")
        until("rate limit surfaced without replay", lambda: "M_LIMIT_EXCEEDED" in app.accessible_controls("--status"))
        assert self.join_attempts == ["check", "join"] and app.selected() == old
        app.press_button("Open replacement")
        until("joined Alice's replacement from refreshed Advanced", lambda: app.selected() == new)
        assert self.join_attempts == ["check", "join", "check", "join"], self.join_attempts
        self.join_target = None
        print("PASS: after a rate limit only an explicit retry checked the tombstone again and joined.", flush=True)
        print("PASS: before sync, Refresh information found Alice's replacement. Bob opened it without another upgrade.", flush=True)
