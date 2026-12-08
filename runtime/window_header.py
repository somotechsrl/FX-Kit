"""Compact shared title bar with independent brand icon and centred title."""
from gi.repository import Gtk,GdkPixbuf


def window_header(title,icon,*,closable=True):
    header=Gtk.HeaderBar(title=title,show_close_button=True)
    header.set_decoration_layout("menu:minimize,maximize" + (",close" if closable else ""))
    header.set_has_subtitle(False)
    label=Gtk.Label(label=title)
    label.get_style_context().add_class('title')
    header.set_custom_title(label)
    header.get_style_context().add_class('fx-kit-titlebar')
    logo=Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(icon),24,24,True))
    logo.get_accessible().set_name('Icona '+title)
    header.pack_start(logo)
    style=Gtk.CssProvider()
    style.load_from_data(b'''
        window.fx-kit-native-shell decoration {
            box-shadow:none; margin:0; padding:0; border:0; border-radius:0;
        }
        headerbar.fx-kit-titlebar {
            min-height:28px; padding:2px 8px; background:#202225; color:#f7f7f7;
        }
        headerbar.fx-kit-titlebar .title {color:#f7f7f7; padding:0; margin:0;}
        headerbar.fx-kit-titlebar button.titlebutton {
            min-width:24px; min-height:24px; padding:0; margin:0; color:#f7f7f7;
        }
    ''')
    Gtk.StyleContext.add_provider_for_screen(header.get_screen(),style,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    return header
