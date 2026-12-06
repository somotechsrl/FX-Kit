"""Build the routing graph consumed by the API and the legacy GTK view."""
from post_fx import Rack
from routing_model import MONITOR_CLIENT, monitor_graph, routing_layout
from tonelib_inputs import routing_endpoints


def performance_layout(ports, config, internal, base_modules, base_sources, post_owners, height_budget=None, *, compact=False):
    modules=dict(base_modules);sources=base_sources
    for client,module in base_modules.items():
        owner=post_owners.get(client)
        number=module.get('loop_number')
        if owner is None and number is None:continue
        rack=owner.rack if owner is not None else Rack(number)
        route=owner.route if owner else None
        target=route[2][0].partition(':')[0] if route else rack.client
        if owner or any(port in ports for port in rack.inputs+rack.outputs):
            modules[client]={**module,'height':34}
            modules[target]=dict(label=rack.label,column=3,order=module.get('order',number),heading='POST FX',
                                 height=34,align_with=client)
            sources=(*sources,client,target)
    display=ports
    if config.get('direct_pre_monitor'):
        modules[MONITOR_CLIENT]=dict(label='Monitor',column=2,order=0,height=34,heading='LOOP / BATTERIA')
        sources=(*sources,MONITOR_CLIENT)
        display=monitor_graph(ports,config)
    layout=routing_layout(display,internal,sources,endpoints=routing_endpoints(ports,config),modules=modules,node_heights={'input':48 if compact else 32,'output':78 if compact else 94},
                          height_budget=height_budget,attached_gap=12 if compact else 0,compact=compact)
    return layout, modules
