"""Shared synthetic output-stage ports for routing policy tests."""
from output_level import OUTPUT_CLIENT


def add_output_stage(ports):
    for channel in (1,2):
        ports[f'{OUTPUT_CLIENT}:input_{channel}']=dict(output=False,audio=True,connections=[])
        ports[f'{OUTPUT_CLIENT}:output_{channel}']=dict(output=True,audio=True,connections=[])
