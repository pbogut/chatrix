"""One-shot location portal for the private D-Bus session in --location."""
import sys
from pathlib import Path

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

DBusGMainLoop(set_as_default=True)
bus = dbus.SessionBus()
name = dbus.service.BusName("org.freedesktop.portal.Desktop", bus)
base = "/org/freedesktop/portal/desktop"
interface = "org.freedesktop.portal.Location"
directory = Path(sys.argv[1])


def record(event):
    with (directory / "location-events").open("a") as log:
        print(event, file=log)


class Session(dbus.service.Object):
    @dbus.service.method("org.freedesktop.portal.Session", in_signature="", out_signature="")
    def Close(self):
        record("close")
        self.remove_from_connection()


class Request(dbus.service.Object):
    @dbus.service.signal("org.freedesktop.portal.Request", signature="ua{sv}")
    def Response(self, status, results):
        pass


class Portal(dbus.service.Object):
    @dbus.service.method("org.freedesktop.DBus.Properties", in_signature="ss", out_signature="v")
    def Get(self, iface, prop):
        if iface == interface and prop == "version":
            return dbus.UInt32(1)
        raise dbus.exceptions.DBusException("org.freedesktop.DBus.Error.UnknownProperty", prop)

    @dbus.service.method(interface, in_signature="a{sv}", out_signature="o", sender_keyword="sender")
    def CreateSession(self, options, sender):
        path = f"{base}/session/{sender[1:].replace('.', '_')}/{options['session_handle_token']}"
        Session(bus, path)
        record("create")
        return dbus.ObjectPath(path)

    @dbus.service.signal(interface, signature="oa{sv}")
    def LocationUpdated(self, session, update):
        pass

    @dbus.service.method(interface, in_signature="osa{sv}", out_signature="o", sender_keyword="sender")
    def Start(self, session, parent, options, sender):
        path = f"{base}/request/{sender[1:].replace('.', '_')}/{options['handle_token']}"
        request = Request(bus, path)
        mode = (directory / "location-mode").read_text()
        record("start " + mode)
        if mode == "wait":
            bus.watch_name_owner(sender, lambda owner: record("disconnect") if not owner else None)

        def respond():
            request.Response(1 if mode == "deny" else 0, {})
            request.remove_from_connection()
            if mode == "allow":
                update = dict(Accuracy=5.0, Altitude=0.0, Speed=-1.0, Heading=-1.0, Description="",
                              Latitude=48.125, Longitude=11.625, Timestamp=(dbus.UInt64(0), dbus.UInt64(0)))
                self.LocationUpdated(base + "/session/other", dict(update, Latitude=-20.0))
                self.LocationUpdated(session, update)
            return False

        GLib.idle_add(respond)
        return dbus.ObjectPath(path)


portal = Portal(bus, base)
record("ready")
GLib.MainLoop().run()
