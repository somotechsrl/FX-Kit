"""Verify a real WebKit blob download asks where to save and honors an edited name."""
import importlib.machinery
import importlib.util
from pathlib import Path
import tempfile
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
loader=importlib.machinery.SourceFileLoader('fx_kit_desktop',str(ROOT/'bin/fx-kit-gui'))
spec=importlib.util.spec_from_loader(loader.name,loader)
app=importlib.util.module_from_spec(spec);loader.exec_module(app)
Gtk,GLib,WebKit2=app.Gtk,app.GLib,app.WebKit2
with tempfile.TemporaryDirectory() as directory:
    destination=Path(directory)/'Nome modificato.fxloop'
    window=Gtk.Window();context=WebKit2.WebContext.new_ephemeral()
    view=WebKit2.WebView.new_with_context(context);window.add(view);window.show_all()
    app.configure_downloads(context,window)
    app.configure_view(view,window,'http://127.0.0.1/')
    results=[];dialogs=[];error=[]
    real_new=Gtk.FileChooserNative.new
    def chooser(*args):
        dialog=real_new(*args);dialogs.append(dialog)
        attempts=0
        def edit_and_accept():
            nonlocal attempts
            attempts+=1
            try:
                if attempts==1:
                    assert dialog.get_visible(), 'Save dialog was not shown'
                    assert dialog.get_current_name()=='La mia scena.fxloop',dialog.get_current_name()
                    dialog.set_current_folder(directory)
                    dialog.set_current_name(destination.name)
                if dialog.get_filename()==str(destination):
                    dialog.emit('response',Gtk.ResponseType.ACCEPT)
                    return False
                if attempts>30:raise AssertionError('Edited destination was not applied')
            except Exception as exc:
                error.append(exc);dialog.emit('response',Gtk.ResponseType.CANCEL)
                return False
            return True
        GLib.timeout_add(100,edit_and_accept)
        return dialog
    def started(_,download):
        download.connect('finished',lambda _: (results.append(True),Gtk.main_quit()))
        download.connect('failed',lambda _,failure: (error.append(failure),Gtk.main_quit()))
    context.connect('download-started',started)
    html='''<html><body><script>
    const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['fxloop-test']));
    a.download='La mia scena.fxloop';document.body.append(a);a.click();
    </script></body></html>'''
    with patch.object(Gtk.FileChooserNative,'new',side_effect=chooser):
        view.load_html(html,'http://127.0.0.1/')
        timer=GLib.timeout_add_seconds(15,lambda: (error.append('Timed out'),Gtk.main_quit(),False)[-1])
        Gtk.main()
        if 'Timed out' not in error:GLib.source_remove(timer)
    window.destroy()
    assert not error,error
    assert results and len(dialogs)==1
    assert destination.read_text()=='fxloop-test'
    print('PASS: WebKit asks for a destination, proposes the scene name, saves using the edited filename')
