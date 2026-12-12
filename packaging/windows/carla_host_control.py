"""Compatibility with the pyliblo bundled in Carla Control for Windows."""

# Export the public names consumed by the bundled Carla-Control launcher.
from _carla_host_control import *  # noqa: F403
from _carla_host_control import CarlaControlServerTCP, CarlaControlServerUDP, LO_TCP, LO_UDP, Server


def _initialize_control_server(protocol):
    def initialize(server, host):
        # The bundled Cython implementation fails to register decorated methods
        # on Python 3.8. Register the same handlers in their declaration order.
        Server.__init__(server, proto=protocol, reg_methods=False)
        for name, function in vars(type(server)).items():
            for spec in getattr(function, "_method_spec", ()):
                server.add_method(spec.path, spec.types, getattr(server, name), spec.user_data)
        server.host = host

    return initialize


CarlaControlServerTCP.__init__ = _initialize_control_server(LO_TCP)
CarlaControlServerUDP.__init__ = _initialize_control_server(LO_UDP)
