"""Common live parameter schema, validation and readback checks."""
import math


def validate_changes(parameters,changes):
    if not isinstance(changes,dict) or not changes:raise ValueError('Nessuna modifica ai parametri')
    known={str(p['id']):p for p in parameters};result=[]
    for ident,value in changes.items():
        p=known.get(str(ident))
        if p is None or p.get('readonly'):raise ValueError('Parametro non modificabile')
        if type(value) not in (int,float) or not math.isfinite(value):raise ValueError('Valore parametro non valido')
        if p.get('options'):
            if value not in [o['value'] for o in p['options']]:raise ValueError('Opzione parametro non valida')
        elif not p['min']<=value<=p['max']:raise ValueError(p['name']+' fuori intervallo')
        step=p.get('step',1);anchor=p.get('min',0)
        if step and abs((value-anchor)/step-round((value-anchor)/step))>1e-4:raise ValueError(p['name']+' non rispetta il passo')
        result.append((p,value))
    return result


def parameter_state(state,parameters):
    return dict(state,parameter_editor=dict(patch=state['patch_number'],slot=state['effect_slot'],effect_id=next(e['id'] for e in state['effects'] if e['slot']==state['effect_slot']),name=state['effect_name'],parameters=parameters))


def verify_changes(parameters,changes):
    actual={str(p['id']):p.get('value') for p in parameters}
    for ident,value in changes.items():
        if actual.get(str(ident)) is None or not math.isclose(actual[str(ident)],value,abs_tol=.02):raise OSError('Modifica parametro non confermata')
