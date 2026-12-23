#!/usr/bin/python3
"""Fake org.pipewire.Telephony service for testing hfp_probe.py on a private bus."""
import subprocess
from gi.repository import Gio, GLib
R = "/org/pipewire/Telephony"; A = R + "/ag1"; C = A + "/call1"; N = "org.pipewire.Telephony"
OM = "<interface name='org.freedesktop.DBus.ObjectManager'><method name='GetManagedObjects'><arg type='a{oa{sa{sv}}}' direction='out'/></method></interface>"
XML = f"<node>{OM}<interface name='{N}.Call1'><method name='Answer'/><method name='Hangup'/></interface></node>"
ifs = Gio.DBusNodeInfo.new_for_xml(XML).interfaces
bus = Gio.bus_get_sync(Gio.BusType.SESSION); loop = GLib.MainLoop()
ag = {N + ".AudioGateway1": {"Address": GLib.Variant("s", "00:00:00:00:00:01")}}
def emit(p, i, s, v): bus.emit_signal(None, p, i, s, v)
def state(s): emit(C, "org.freedesktop.DBus.Properties", "PropertiesChanged", GLib.Variant("(sa{sv}as)", (N + ".Call1", {"State": GLib.Variant("s", s)}, [])))
def ring():
    emit(A, "org.freedesktop.DBus.ObjectManager", "InterfacesAdded", GLib.Variant("(oa{sa{sv}})", (C, {N + ".Call1": {"State": GLib.Variant("s", "incoming"), "LineIdentification": GLib.Variant("s", "+910000000042")}})))
def handle(_c, _s, path, _i, m, _p, inv):
    if m == "GetManagedObjects":
        inv.return_value(GLib.Variant("(a{oa{sa{sv}}})", ({A: ag} if path == R else {},)))
        return
    inv.return_value(None)
    if m == "Answer": state("active")
    else:
        state("disconnected")
        emit(A, "org.freedesktop.DBus.ObjectManager", "InterfacesRemoved", GLib.Variant("(oas)", (C, [N + ".Call1"])))
for p, i in ((R, ifs[0]), (A, ifs[0]), (C, ifs[1])): bus.register_object(p, i, handle, None, None)
Gio.bus_own_name_on_connection(bus, N, 0, None, None)
GLib.timeout_add(int(__import__("os").environ.get("RING_MS", "1500")), ring); GLib.timeout_add_seconds(int(__import__("os").environ.get("MOCK_SECONDS", "40")), loop.quit); loop.run()
