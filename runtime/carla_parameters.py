"""Translate Carla's advertised plugin ports to the common live parameter schema."""
import math


def parameters(host,slot):
    from carla_backend import (PARAMETER_INPUT,PARAMETER_IS_BOOLEAN,PARAMETER_IS_INTEGER,
                               PARAMETER_IS_ENABLED,PARAMETER_IS_READ_ONLY,PARAMETER_USES_SCALEPOINTS)
    result=[]
    for index in range(host.get_parameter_count(slot)):
        data=host.get_parameter_data(slot,index);hints=data['hints']
        if not hints & PARAMETER_IS_ENABLED:continue
        info=host.get_parameter_info(slot,index);ranges=host.get_parameter_ranges(slot,index)
        minimum,maximum=float(ranges['min']),float(ranges['max'])
        value=float(host.get_current_parameter_value(slot,index))
        if not all(math.isfinite(number) for number in (minimum,maximum,value)) or minimum>maximum:continue
        parameter=dict(id=str(index),name=info['name'],unit=info.get('unit',''),min=minimum,max=maximum,
                       step=1 if hints & PARAMETER_IS_INTEGER else 0,
                       ui_step=ranges.get('step',0),value=value,
                       readonly=data['type']!=PARAMETER_INPUT or bool(hints & PARAMETER_IS_READ_ONLY) or minimum==maximum)
        if hints & PARAMETER_IS_BOOLEAN:
            parameter['options']=[dict(value=minimum,label='Off'),dict(value=maximum,label='On')]
            parameter['step']=0
        elif hints & PARAMETER_USES_SCALEPOINTS and info.get('scalePointCount',0):
            parameter['options']=[host.get_parameter_scalepoint_info(slot,index,point) for point in range(info['scalePointCount'])]
            parameter['step']=0
        result.append(parameter)
    return result
