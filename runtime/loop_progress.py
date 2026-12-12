"""Display-only interpolation of audio position; never controls transport."""
import math


def record_waiting(state):
    """REC is armed until the audio engine actually enters recording."""
    return bool(state.get('ready') and state.get('state') not in (2, 3, 5)
                and (state.get('state') == 1 or state.get('intro_pending') or state.get('record_pending')))


def record_wait_notice(loops):
    from multi_loop import context_name
    numbers = [context_name(number) for number, loop in enumerate(loops, 1) if record_waiting(loop)]
    return ', '.join(numbers) + ' · attesa Sync' if numbers else ''


class LoopProgress:
    # A missing telemetry stream must not leave an apparently playing loop.
    max_prediction = .3
    correction_time = .15

    def __init__(self):
        self.value = 0.
        self.fraction = 0.
        self.duration = 0.
        self.running = False
        self.sample_at = self.draw_at = 0.

    def moving(self, now):
        return self.running and now < self.sample_at + self.max_prediction

    def advance(self, now):
        if not self.running:
            return self.value
        until = min(now, self.sample_at + self.max_prediction)
        elapsed = max(0., until - self.draw_at)
        if elapsed:
            step = elapsed / self.duration
            predicted = self.value + step
            target = self.fraction + (until - self.sample_at) / self.duration
            error = (target - predicted + .5) % 1. - .5
            correction = error * (1. - math.exp(-elapsed / self.correction_time))
            # Correct small timing jitter gradually without ever moving backwards.
            correction = max(-step / 2, min(step / 2, correction))
            self.value = (predicted + correction) % 1.
        self.draw_at = max(self.draw_at, until)
        return self.value

    def update(self, fraction, duration, running, now):
        running = bool(running and duration > 0)
        self.advance(now)
        reset = running != self.running or duration != self.duration
        if running and not reset and fraction != self.fraction:
            error = (fraction - self.value + .5) % 1. - .5
            reset = abs(error) * duration > .3
        if reset or not running:
            self.value = fraction
        if reset or fraction != self.fraction or not running:
            self.sample_at = now
            self.draw_at = now
        self.fraction = fraction
        self.duration = duration
        self.running = running
