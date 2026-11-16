"""Shared fill intervals and event selection from the packaged drum phrases."""
FILL_INTERVALS=(0,2,4,8,12,16)


def notes_for_fill(pattern, interval):
    if interval not in FILL_INTERVALS:raise ValueError('Intervallo fill non valido')
    variants=pattern['variants']
    if str(interval) in variants:return variants[str(interval)]
    # New intervals use the original fill at the same bar position, preserving
    # authored accents and the crash on the bar immediately after each fill.
    def selected(beat):
        bar=int(beat//pattern['meter'])
        return (bar+1)%interval==0 or (bar>0 and bar%interval==0)
    notes=[note for note in variants['0'] if not selected(note[0])]
    notes.extend(note for note in variants['2'] if selected(note[0]))
    return sorted(notes,key=lambda note:(note[0],note[1]))
