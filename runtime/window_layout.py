"""Geometry shared by the performance host and its two embedded applications."""
import json,re


def load_geometry(path,minimum=(848,600)):
    try:
        data = json.loads(path.read_text())
        if not isinstance(data, dict):return None
        if any(type(data.get(key)) is not int for key in ('x', 'y', 'width', 'height')):return None
        if data['width'] < minimum[0] or data['height'] < minimum[1]:return None
        return {key: data[key] for key in ('x', 'y', 'width', 'height')}
    except (OSError, ValueError):
        return None


def save_geometry(path, geometry):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(geometry) + '\n')
    temporary.replace(path)


def fit_geometry(geometry, areas, fallback,minimum=(848,600)):
    """Keep the saved window on its monitor, or use the current one if removed."""
    x, y, width, height = (geometry[key] for key in ('x', 'y', 'width', 'height'))
    def overlap(area):
        ax, ay, aw, ah = area
        return max(0, min(x + width, ax + aw) - max(x, ax)) * max(0, min(y + height, ay + ah) - max(y, ay))
    area = max(areas, key=overlap, default=fallback)
    if not overlap(area):area = fallback
    ax, ay, aw, ah = area
    width = max(minimum[0], min(width, aw));height = max(minimum[1], min(height, ah))
    x = max(ax, min(x, ax + aw - width));y = max(ay, min(y, ay + ah - height))
    return dict(geometry, x=x, y=y, width=width, height=height)


def minimum_size(hints, default=(848, 187)):
    match = re.search(r'minimum size:\s*(\d+) by (\d+)', hints)
    return tuple(map(int, match.groups())) if match else default


def content_minimum(looper=(848, 187), tone=(848, 300), scale=1):
    """Minimum of the embedded content, excluding GTK's header and controls."""
    width=max(848, looper[0], tone[0])
    height=max(160, looper[1]) + max(300, tone[1])
    return (width+scale-1)//scale, (height+scale-1)//scale


def sizes(width, height, looper_height=187):
    # wxGTK's minimum differs between distributions. Never allocate less than
    # the application's own minimum: Openbox otherwise grows it below the host.
    bottom = max(160, looper_height)
    top = max(1, height - bottom)
    return (0, top, width, bottom), (0, 0, width, top)


def content_geometry(width,height,area,decorations=(24,48)):
    """Fit requested content inside the monitor work area, including decorations."""
    x,y,available_width,available_height=area
    width=max(1,min(width,available_width-decorations[0]))
    height=max(1,min(height,available_height-decorations[1]))
    return dict(x=x+(available_width-width)//2,y=y+12,width=width,height=height)


def content_window_height(window, content, minimum=600, maximum=None, viewport=None):
    """Use the current width and measured chrome; ignore old saved excess height."""
    width=content.get_allocated_width()
    chrome=max(0,window.get_size()[1]-(viewport if viewport is not None else content).get_allocated_height())
    height=max(minimum,content.get_preferred_height_for_width(width)[1]+chrome)
    return min(height,maximum) if maximum is not None else height
