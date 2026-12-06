"""Shared FX-Kit translation catalogs, used by the desktop and web server."""
from functools import lru_cache
import json
import os
from pathlib import Path

LANGUAGES = ('it', 'en')
DIRECTORY = Path(__file__).with_name('locales')


def language(*preferences):
    for preference in (*preferences, os.environ.get('FX_KIT_LANGUAGE', ''), os.environ.get('LANG', '')):
        for value in preference.split(','):
            code = value.split(';', 1)[0].strip().lower()[:2]
            if code in LANGUAGES:
                return code
    return 'it'


@lru_cache(maxsize=len(LANGUAGES))
def catalog(code):
    return json.loads((DIRECTORY / (code + '.json')).read_text())


def translate(message, code=None):
    return catalog(code or language()).get(message, message)
