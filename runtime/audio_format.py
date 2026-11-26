"""Shared presentation of audio levels, independent of panels and routing."""
def meter_fraction(db):return 0. if db is None else max(0.,min(1.,(db+60)/66))

def db_text(db):return '—' if db is None else '−∞ dB' if db < -120 else f'{db:.1f} dB'
