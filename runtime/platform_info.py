"""Shared platform identity for native and browser interfaces."""
import platform


def architecture_label():
    machine=platform.machine().lower()
    return {'x86_64':'AMD64','amd64':'AMD64','aarch64':'ARM64','arm64':'ARM64',
            'armv7l':'ARMHF','armv8l':'ARMHF'}.get(machine,machine.upper())


def application_title(name='FX-Kit'):
    return f'{name} · {architecture_label()}'
