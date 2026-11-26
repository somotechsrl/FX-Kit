"""Content-sized shared fields with height-for-width wrapping."""
from gi.repository import Gtk, Gdk, Pango


def compact_selector(name,chars=18):
    """A stable, content-sized selector shared by scene and set-list controls."""
    selector=Gtk.ComboBoxText()
    selector.set_popup_fixed_width(False);selector.set_hexpand(False);selector.set_halign(Gtk.Align.START)
    selector.get_accessible().set_name(name)
    selector.set_size_request(selector.create_pango_layout('0'*chars).get_pixel_size()[0]+36,-1)
    renderer=selector.get_cells()[0]
    renderer.set_property('ellipsize',Pango.EllipsizeMode.END)
    renderer.set_property('width-chars',chars);renderer.set_property('max-width-chars',chars)
    return selector


def dock_controls(box, controls):
    """Keep a panel's action group at its bottom, without growing the controls."""
    parent=controls.get_parent()
    if parent is not None:parent.remove(controls)
    box.pack_end(controls,False,False,0)
    return controls


class MeasuredContainer(Gtk.Container):
    def __init__(self):
        self.fields=[]
        super().__init__();self.set_has_window(False)
    def do_add(self,child):
        self.fields.append(child);child.set_parent(self);self.queue_resize()
    def do_remove(self,child):
        self.fields.remove(child);child.unparent();self.queue_resize()
    def do_forall(self,include_internals,callback):
        for child in tuple(getattr(self,'fields',())):callback(child)
    def do_get_request_mode(self):return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH
    def do_get_preferred_height_for_width(self,width):
        height=self.placements(width)[1];return height,height
    def do_get_preferred_height(self):
        return self.do_get_preferred_height_for_width(self.do_get_preferred_width()[1])
    def do_size_allocate(self,allocation):
        self.set_allocation(allocation)
        for child,x,y,width,height in self.placements(allocation.width)[0]:
            rect=Gdk.Rectangle();rect.x=allocation.x+x;rect.y=allocation.y+y;rect.width=width;rect.height=height
            child.size_allocate(rect)


class CompactFields(MeasuredContainer):
    def __init__(self,spacing=4,row_spacing=2):
        self.spacing=spacing;self.row_spacing=row_spacing
        super().__init__();self.set_halign(Gtk.Align.START)
    def do_get_preferred_width(self):
        sizes=[child.get_preferred_width() for child in self.fields if child.get_visible()]
        minimum=max((size[0] for size in sizes),default=0)
        natural=sum(size[1] for size in sizes)+self.spacing*max(0,len(sizes)-1)
        return minimum,max(minimum,natural)
    def placements(self,width):return self.place_fields(self.fields,width)
    def place_fields(self,fields,width):
        width=max(1,width);x=y=row_height=0;items=[]
        for child in fields:
            if not child.get_visible():continue
            child_width=min(width,child.get_preferred_width()[1])
            child_height=child.get_preferred_height_for_width(child_width)[1]
            if x and x+child_width>width:x=0;y+=row_height+self.row_spacing;row_height=0
            items.append((child,x,y,child_width,child_height))
            x+=child_width+self.spacing;row_height=max(row_height,child_height)
        return items,y+row_height


class GroupedFields(CompactFields):
    """Reflow the same controls into explicit wide/narrow row groups."""
    def __init__(self,groups,narrow_groups,spacing=8,row_spacing=6):
        super().__init__(spacing,row_spacing);self.groups=groups;self.narrow_groups=narrow_groups
    def group_width(self,indices):
        children=[self.fields[i] for i in indices if self.fields[i].get_visible()]
        return sum(child.get_preferred_width()[1] for child in children)+self.spacing*max(0,len(children)-1)
    def do_get_preferred_width(self):
        minimum=max((child.get_preferred_width()[0] for child in self.fields),default=0)
        return minimum,max(minimum,max((self.group_width(row) for row in self.groups),default=0))
    def placements(self,width):
        groups=self.narrow_groups if any(self.group_width(row)>width for row in self.groups) else self.groups
        result=[];y=0
        for row in groups:
            items,height=self.place_fields([self.fields[i] for i in row],width)
            result.extend((child,x,dy+y,w,h) for child,x,dy,w,h in items);y+=height+self.row_spacing
        return result,max(0,y-self.row_spacing)


class PanelPair(MeasuredContainer):
    """Equal columns and height, stacked when each panel would be too narrow."""
    def __init__(self,left,right,min_panel_width=480,spacing=6):
        self.min_panel_width=min_panel_width;self.spacing=spacing
        super().__init__();self.add(left);self.add(right)
        self.titles=Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)
        for frame in (left,right):self.titles.add_widget(frame.title)
    def do_get_preferred_width(self):
        sizes=[field.get_preferred_width() for field in self.fields]
        return max((size[0] for size in sizes),default=0),2*self.min_panel_width+self.spacing
    def placements(self,width):
        width=max(1,width)
        if width>=2*self.min_panel_width+self.spacing:
            left_width=(width-self.spacing)//2;right_width=width-self.spacing-left_width
            height=max(field.get_preferred_height_for_width(w)[1] for field,w in zip(self.fields,(left_width,right_width)))
            return [(self.fields[0],0,0,left_width,height),(self.fields[1],left_width+self.spacing,0,right_width,height)],height
        items=[];y=0
        for field in self.fields:
            height=field.get_preferred_height_for_width(width)[1];items.append((field,0,y,width,height));y+=height+self.spacing
        return items,max(0,y-self.spacing)


class CenteredFields(CompactFields):
    def __init__(self,spacing=10,row_spacing=8):
        super().__init__(spacing,row_spacing);self.set_halign(Gtk.Align.FILL)
    def placements(self,width):
        items,height=super().placements(width)
        rows={}
        for item in items:rows.setdefault(item[2],[]).append(item)
        centered=[]
        for row in rows.values():
            extent=max(x+w for child,x,y,w,h in row);offset=max(0,(width-extent)//2)
            centered.extend((child,x+offset,y,w,h) for child,x,y,w,h in row)
        return centered,height


class PanelAside(MeasuredContainer):
    def __init__(self,main,aside,aside_width=340,min_main_width=400,spacing=8,aside_first=False):
        self.aside_width=aside_width;self.min_main_width=min_main_width;self.spacing=spacing;self.aside_first=aside_first
        super().__init__();self.add(main);self.add(aside)
    def do_get_preferred_width(self):
        minimum=max((field.get_preferred_width()[0] for field in self.fields),default=0)
        return minimum,max(minimum,self.min_main_width+self.aside_width+self.spacing)
    def placements(self,width):
        main,aside=self.fields;aside_width=max(self.aside_width,aside.get_preferred_width()[0])
        if width>=max(self.min_main_width,main.get_preferred_width()[0])+aside_width+self.spacing:
            main_width=width-aside_width-self.spacing
            height=max(main.get_preferred_height_for_width(main_width)[1],aside.get_preferred_height_for_width(aside_width)[1])
            return [(main,aside_width+self.spacing if self.aside_first else 0,0,main_width,height),
                    (aside,0 if self.aside_first else main_width+self.spacing,0,aside_width,height)],height
        a=main.get_preferred_height_for_width(width)[1];b=aside.get_preferred_height_for_width(width)[1]
        return [(main,0,b+self.spacing if self.aside_first else 0,width,a),
                (aside,0,0 if self.aside_first else a+self.spacing,width,b)],a+b+self.spacing


class InfoButton(Gtk.Button):
    """Keyboard/touch accessible contextual information, outside the panel layout."""
    def __init__(self,text,name='Informazioni'):
        super().__init__(label='i')
        self.get_accessible().set_name(name)
        self.connect('clicked',self.show_information,text)
    def show_information(self,button,text):
        popup=Gtk.Popover.new(button)
        label=Gtk.Label(label=text,xalign=0);label.set_line_wrap(True)
        label.set_max_width_chars(44);label.set_selectable(True)
        for side in ('top','bottom','start','end'):getattr(label,'set_margin_'+side)(10)
        popup.add(label);popup.show_all();popup.popup()


class PerformanceHeader(MeasuredContainer):
    """Drums, inputs and set lists; the last column aligns with Master below."""
    def __init__(self,drums,mixer,setlists,master,drums_min=380,mixer_width=700,side_width=320,spacing=8):
        self.drums_min=drums_min;self.mixer_width=mixer_width;self.side_width=side_width;self.spacing=spacing
        super().__init__()
        for child in (drums,mixer,setlists):self.add(child)
        self.side_sizes=Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        for child in (setlists,master):self.side_sizes.add_widget(child)
        self.titles=Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)
        for child in self.fields:self.titles.add_widget(child.title)
    def do_get_preferred_width(self):
        minimum=max(child.get_preferred_width()[0] for child in self.fields)
        return minimum,max(minimum,self.drums_min+self.mixer_width+self.side_width+2*self.spacing)
    def placements(self,width):
        width=max(1,width);drums,mixer,setlists=self.fields
        side=max(self.side_width,setlists.get_preferred_width()[0])
        middle=max(self.mixer_width,mixer.get_preferred_width()[0])
        if width>=self.drums_min+middle+side+2*self.spacing:
            left=width-middle-side-2*self.spacing
            sizes=(left,middle,side);height=max(child.get_preferred_height_for_width(w)[1] for child,w in zip(self.fields,sizes))
            items=[];x=0
            for child,w in zip(self.fields,sizes):items.append((child,x,0,w,height));x+=w+self.spacing
            return items,height
        if width>=2*self.drums_min+self.spacing:
            left=(width-self.spacing)//2;right=width-self.spacing-left
            height=max(drums.get_preferred_height_for_width(left)[1],mixer.get_preferred_height_for_width(right)[1])
            last=setlists.get_preferred_height_for_width(width)[1]
            return [(drums,0,0,left,height),(mixer,left+self.spacing,0,right,height),(setlists,0,height+self.spacing,width,last)],height+self.spacing+last
        items=[];y=0
        for child in self.fields:
            height=child.get_preferred_height_for_width(width)[1];items.append((child,0,y,width,height));y+=height+self.spacing
        return items,y-self.spacing


def performance_row(editor,master):
    return PanelAside(editor,master,aside_width=320,min_main_width=380,spacing=8)
