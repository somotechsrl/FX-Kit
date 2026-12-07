"""Shared presentation of audio levels, independent of panels and routing."""
import math

MAX_GAIN_DB = 6.0


def peak_db(peak):
    return 20*math.log10(peak) if peak and peak>0 else -121. if peak is not None else None


def meter_fraction(db):return 0. if db is None else max(0.,min(1.,(db+60)/66))

def db_text(db):return '—' if db is None else '−∞ dB' if db < -120 else f'{db:.1f} dB'
