"""Keep GTK's paint clock independent of lost X11 compositor acknowledgements."""
import gi
gi.require_version('GdkX11','3.0')
from gi.repository import GObject,Gtk,GdkX11

_HOOK=None


def configure(window):
    native=window.get_window()
    if isinstance(native,GdkX11.X11Window):native.set_frame_sync_enabled(False)


def realized(widget):
    if isinstance(widget,Gtk.Window):configure(widget)
    return True


def install():
    global _HOOK
    if _HOOK is not None:return
    _HOOK=GObject.add_emission_hook(Gtk.Widget,'realize',realized)
    for window in Gtk.Window.list_toplevels():configure(window)
