"""Read native GFX1 controller assignments without changing vendor presets.

The native effect tree contains length-delimited parameter blocks, followed by
branch lists. Controller records end each parameter block; embedded NAM/IR data
are opaque and remain untouched. Controls belong to effects, independently of
where those effects appear in the chain.
"""
from collections import Counter
from pathlib import Path
import math
import struct
import xml.etree.ElementTree as ET

CONTROLLER_COUNT = 8
RECORD = struct.Struct('<BII2d')


def parameter_bindings(payload):
    if len(payload) < 9 or payload[0] != 2:
        raise ValueError('Formato parametri ToneLib GFX non supportato')
    candidates = []
    for count in range(min(128, (len(payload) - 9) // RECORD.size) + 1):
        start = len(payload) - 4 - RECORD.size * count
        if start < 5 or struct.unpack_from('<I', payload, start)[0] != count:
            continue
        records = [RECORD.unpack_from(payload, start + 4 + RECORD.size * i) for i in range(count)]
        if all(kind in (0, 1) and controller < CONTROLLER_COUNT and parameter <= 4096
               and math.isfinite(low) and math.isfinite(high) and 0 <= low <= 1 and 0 <= high <= 1
               for kind, controller, parameter, low, high in records):
            candidates.append(records)
    if not candidates:
        raise ValueError('Assegnazioni ToneLib GFX non leggibili')
    return max(candidates, key=len)


def preset_bindings(path):
    data = Path(path).read_bytes()
    if (len(data) < 80 or data[:4] != b'GFX1' or data[24:28] != b'4.0\0'
            or struct.unpack_from('<I', data, 32)[0] != len(data) - 40):
        raise ValueError('Preset ToneLib GFX incompleto o non supportato')
    name_end = data.index(0, 44)
    description_end = data.index(0, name_end + 1)
    position = description_end + 30
    effects = []

    def integer():
        nonlocal position
        if position + 4 > len(data):
            raise ValueError('Preset ToneLib GFX incompleto')
        value = struct.unpack_from('<I', data, position)[0]
        position += 4
        return value

    def chain(count, depth=0):
        nonlocal position
        if count > 128 or depth > 16 or len(effects) + count > 256:
            raise ValueError('Catena ToneLib GFX non supportata')
        for _ in range(count):
            if position + 36 > len(data):
                raise ValueError('Preset ToneLib GFX incompleto')
            enabled = struct.unpack_from('<I', data, position + 12)[0]
            size = struct.unpack_from('<I', data, position + 32)[0]
            position += 36
            if enabled not in (0, 1) or position + size > len(data):
                raise ValueError('Preset ToneLib GFX incompleto')
            records = parameter_bindings(memoryview(data)[position:position + size])
            effects.append(dict(enabled=bool(enabled), bindings=records))
            position += size
            branches = integer()
            if branches > 16:
                raise ValueError('Rami ToneLib GFX non supportati')
            for _ in range(branches):
                chain(integer(), depth + 1)

    chain(integer())
    if position + 12 != len(data):
        raise ValueError('Struttura preset ToneLib GFX non supportata')
    # A controller shared with another effect/parameter cannot isolate On/Off.
    uses = Counter(binding[1] for effect in effects for binding in effect['bindings'])
    for effect in effects:
        available = [controller for kind, controller, parameter, low, high in effect.pop('bindings')
                     if kind == 1 and parameter == 0 and low == 0 and high == 1 and uses[controller] == 1]
        effect['controller'] = available[0] if len(available) == 1 else None
    return dict(number=struct.unpack_from('<I', data, 28)[0] + 1,
                name=data[44:name_end].decode('utf-8'), effects=effects)


def midi_bindings(path):
    controls = {}
    for mapping in ET.parse(path).findall("VALUE[@name='midi_ctrls']/MidiCtrlsMappings/mapping"):
        ident = int(mapping.get('cmdId', '-1'), 16) - 0x1f
        if not 0 <= ident < CONTROLLER_COUNT:
            continue
        value = int(mapping.get('ctrl', '0'), 16)
        channel = (value >> 16) & 255
        if value >> 24 == 0x21 and 1 <= channel <= 16:
            controls[ident] = ((value >> 8) & 127, channel - 1)
    counts = Counter(controls.values())
    return {ident: address for ident, address in controls.items() if counts[address] == 1}
