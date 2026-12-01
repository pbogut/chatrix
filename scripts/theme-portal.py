"""Desktop color scheme on the private D-Bus session used by --themes."""
import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

DBusGMainLoop(set_as_default=True)
settings = "org.freedesktop.portal.Settings"


class Settings(dbus.service.Object):
    scheme = 2
    reduced_motion = 0

    @dbus.service.method(settings, in_signature="ss", out_signature="v")
    def Read(self, namespace, key):
        if (namespace, key) == ("org.freedesktop.appearance", "color-scheme"):
            return dbus.UInt32(self.scheme)
        if (namespace, key) == ("org.freedesktop.appearance", "reduced-motion"):
            return dbus.UInt32(self.reduced_motion)
        raise dbus.exceptions.DBusException("org.freedesktop.portal.Error.NotFound", key)

    @dbus.service.signal(settings, signature="ssv")
    def SettingChanged(self, namespace, key, value):
        pass

    @dbus.service.method("test.chatrix.Appearance", in_signature="u", out_signature="")
    def SetScheme(self, scheme):
        self.scheme = scheme
        self.SettingChanged("org.freedesktop.appearance", "color-scheme", dbus.UInt32(scheme))

    @dbus.service.method("test.chatrix.Appearance", in_signature="u", out_signature="")
    def SetReducedMotion(self, value):
        self.reduced_motion = value
        self.SettingChanged("org.freedesktop.appearance", "reduced-motion", dbus.UInt32(value))


bus = dbus.SessionBus()
name = dbus.service.BusName("org.freedesktop.portal.Desktop", bus)
portal = Settings(bus, "/org/freedesktop/portal/desktop")
print("ready", flush=True)
GLib.MainLoop().run()
