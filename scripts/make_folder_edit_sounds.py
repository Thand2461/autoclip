"""Synthesise the background music and sound effects of folder edit (needs numpy and ffmpeg).

Everything is computed here from oscillators and noise. No recording, sample or loop is used,
so the files carry no third-party rights. Run: python scripts/make_folder_edit_sounds.py
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

RATE = 48000
OUT = Path(__file__).resolve().parents[1] / "backend" / "assets" / "sounds"
rng = np.random.default_rng(7)


def hz(note: float) -> float:
    return 440.0 * 2 ** ((note - 69) / 12)


def clock(seconds: float) -> np.ndarray:
    return np.arange(int(seconds * RATE)) / RATE


def band(signal: np.ndarray, low: float, high: float) -> np.ndarray:
    """Smooth band-pass through the spectrum."""
    spectrum = np.fft.rfft(signal)
    f = np.fft.rfftfreq(len(signal), 1 / RATE)
    shape = 1 / (1 + (f / high) ** 4) * (1 if low <= 0 else 1 / (1 + (low / np.maximum(f, 1e-6)) ** 4))
    return np.fft.irfft(spectrum * shape, len(signal))


def keys(note: float, seconds: float) -> np.ndarray:
    """Soft electric piano: a sine whose brightness fades faster than its level."""
    t = clock(seconds)
    f = hz(note)
    tone = np.sin(2 * np.pi * f * t + 1.4 * np.exp(-t * 5) * np.sin(2 * np.pi * f * 2 * t)) + 0.15 * np.exp(-t * 9) * np.sin(2 * np.pi * f * 7 * t)
    return tone * np.exp(-t * 1.5) * np.minimum(1, t / 0.006) * np.minimum(1, (seconds - t) / 0.05)


def pluck(note: float, seconds: float) -> np.ndarray:
    t = clock(seconds)
    f = hz(note)
    tone = sum(np.sin(2 * np.pi * f * k * t) / k ** 1.3 * np.exp(-t * (3 + 2.2 * k)) for k in range(1, 9))
    return tone * np.minimum(1, t / 0.003) * np.minimum(1, (seconds - t) / 0.03)


def pad(note: float, seconds: float) -> np.ndarray:
    t = clock(seconds)
    f = hz(note)
    tone = sum(np.sin(2 * np.pi * f * d * k * t + p) / k ** 2 for d, p in ((0.997, 0), (1.003, 2)) for k in (1, 2, 3))
    return tone * np.minimum(1, t / 0.5) * np.minimum(1, (seconds - t) / 0.5) * 0.5


def bass(note: float, seconds: float, bright: float = 0.25) -> np.ndarray:
    t = clock(seconds)
    f = hz(note)
    tone = np.sin(2 * np.pi * f * t) + bright * np.sin(4 * np.pi * f * t) + bright / 2 * np.sin(6 * np.pi * f * t)
    return tone * np.exp(-t * 2) * np.minimum(1, t / 0.006) * np.minimum(1, (seconds - t) / 0.03)


def kick(level: float = 1.0) -> np.ndarray:
    t = clock(0.32)
    return level * np.sin(2 * np.pi * (48 * t + 5.5 * (1 - np.exp(-t * 28)))) * np.exp(-t * 11) * np.minimum(1, t / 0.002)


def noise(seconds: float, low: float, high: float, decay: float) -> np.ndarray:
    t = clock(seconds)
    return band(rng.standard_normal(len(t)), low, high) * np.exp(-t * decay)


class Track:
    def __init__(self, bpm: float, bars: int):
        self.beat = 60 / bpm
        self.length = round(bars * 4 * self.beat * RATE)
        self.dry = np.zeros((2, self.length))
        self.wet = np.zeros((2, self.length))

    def add(self, sound: np.ndarray, beat: float, level: float, pan: float = 0.0, room: float = 0.2) -> None:
        # Tails wrap to the start, so the loop has no seam.
        at = (round(beat * self.beat * RATE) + np.arange(len(sound))) % self.length
        for side, gain in enumerate((np.sqrt((1 - pan) / 2), np.sqrt((1 + pan) / 2))):
            np.add.at(self.dry[side], at, sound * level * gain)
            np.add.at(self.wet[side], at, sound * level * gain * room)

    def mix(self) -> np.ndarray:
        t = clock(1.6)
        result = self.dry.copy()
        for side in range(2):
            tail = np.zeros(self.length)
            tail[:len(t)] = band(rng.standard_normal(len(t)), 250, 5000) * np.exp(-t * 4.2)
            tail /= np.sqrt((tail ** 2).sum())
            result[side] += np.fft.irfft(np.fft.rfft(self.wet[side]) * np.fft.rfft(tail), self.length)
        return np.tanh(result / np.abs(result).max() * 1.3)


def calm() -> np.ndarray:
    track = Track(78, 20)
    chords = [(48, 55, 59, 64, 67), (45, 52, 55, 60, 64), (41, 48, 52, 57, 60), (43, 50, 55, 59, 62)]
    hat = noise(0.09, 6000, 11000, 60)
    for bar in range(20):
        chord, at = chords[bar % 4], bar * 4
        for i, note in enumerate(chord[1:]):
            track.add(keys(note, 3 * track.beat), at + i * 0.03, 0.17, (i - 1.5) * 0.25, 0.5)
            track.add(keys(note + 12 * (i == 3), 1.4 * track.beat), at + 2.5 + i * 0.02, 0.1, (1.5 - i) * 0.25, 0.5)
            track.add(pad(note, 4.4 * track.beat), at, 0.045, (i - 1.5) * 0.4, 0.6)
        track.add(bass(chord[0] - 12, 1.8 * track.beat, 0.15), at, 0.36, 0, 0)
        track.add(bass(chord[0] - 12, 1.2 * track.beat, 0.15), at + 2.5, 0.26, 0, 0)
        if bar % 4 == 3 or bar % 8 == 5:
            for k, note in enumerate((76, 74, 71)):
                track.add(keys(note, 1.5 * track.beat), at + 2 + k * 0.5, 0.1, 0.3, 0.7)
        if bar >= 2:
            track.add(kick(), at, 0.34, 0, 0.03)
            track.add(kick(), at + 2.5, 0.24, 0, 0.03)
            for k in range(8):
                track.add(hat, at + k * 0.5 + (0.06 if k % 2 else 0), 0.035 + 0.02 * (k % 2), 0.25, 0.1)
            for k in (1, 3):
                track.add(noise(0.16, 1200, 6000, 26), at + k, 0.075, -0.1, 0.4)
    return track.mix()


def bright() -> np.ndarray:
    track = Track(108, 28)
    chords = [(48, 60, 64, 67, 72), (43, 59, 62, 67, 71), (45, 60, 64, 69, 72), (41, 60, 65, 69, 72)]
    order = (0, 2, 1, 3, 2, 1, 3, 2)
    for bar in range(28):
        chord, at = chords[bar % 4], bar * 4
        for k in range(8):
            track.add(pluck(chord[1:][order[k]] + 12 * (bar % 8 >= 4 and k % 4 == 3), 1.2 * track.beat), at + k * 0.5, 0.2 + 0.05 * (k % 4 == 0), 0.35 - 0.1 * k, 0.35)
        for strum in (0, 1.5, 2.5):
            for i, note in enumerate(chord[1:]):
                track.add(pluck(note, 0.9 * track.beat), at + strum + i * 0.025, 0.09, -0.35, 0.3)
        for k in (0, 1.5, 2, 3.5):
            track.add(bass(chord[0] - 12, 0.9 * track.beat, 0.3), at + k, 0.3, 0, 0)
        if bar >= 2:
            for k in (0, 2):
                track.add(kick(), at + k, 0.42, 0, 0.03)
            for k in (1, 3):
                for d in (0, 0.02, 0.045):
                    track.add(noise(0.12, 900, 5000, 38), at + k + d, 0.075, 0, 0.45)
            for k in range(8):
                track.add(noise(0.05, 5000, 11000, 80), at + k * 0.5, 0.03 + 0.03 * (k % 2), -0.3, 0.1)
    return track.mix()


def drive() -> np.ndarray:
    track = Track(118, 32)
    chords = [(45, 57, 60, 64), (41, 57, 60, 65), (48, 55, 60, 64), (43, 55, 59, 62)]
    for bar in range(32):
        chord, at = chords[bar // 2 % 4], bar * 4
        for k in range(8):
            track.add(bass(chord[0] - 12 + 12 * (k == 7), 0.45 * track.beat, 0.6), at + k * 0.5, 0.3 if k % 2 else 0.2, 0, 0)
        if bar % 2 == 0:
            for i, note in enumerate(chord[1:]):
                track.add(pad(note + 12, 8.3 * track.beat), at, 0.06, (i - 1) * 0.6, 0.6)
        for k, step in enumerate((0, 0.75, 1.5, 2.25, 3)):
            track.add(pluck(chord[1:][k % 3] + 12, 0.7 * track.beat), at + step, 0.14, 0.4 * (-1) ** k, 0.5)
        if bar >= 2:
            for k in range(4):
                track.add(kick(), at + k, 0.46, 0, 0.02)
                track.add(noise(0.07, 6000, 12000, 45), at + k + 0.5, 0.065, 0.2, 0.1)
            for k in (1, 3):
                track.add(noise(0.18, 900, 6000, 24), at + k, 0.12, 0, 0.35)
    return track.mix()


def whoosh() -> np.ndarray:
    """Air passing by: noise whose centre rises, then falls."""
    t = clock(0.5)
    source = rng.standard_normal(len(t))
    steps = 24
    centres = 500 * 2 ** (3.0 * np.sin(np.pi * np.linspace(0, 1, steps)))
    position = np.linspace(0, steps - 1, len(t))
    result = sum(band(source, c * 0.7, c * 1.4) * np.clip(1 - np.abs(position - i), 0, 1) for i, c in enumerate(centres))
    level = np.sin(np.pi * (t / 0.5) ** 0.8) ** 2
    return np.stack([result * level * (1 - t), result * level * (0.5 + t)])


def pop() -> np.ndarray:
    t = clock(0.14)
    return np.sin(2 * np.pi * (380 * t + 1900 * t ** 2)) * np.exp(-t * 32) * np.minimum(1, t / 0.002)


def hit() -> np.ndarray:
    t = clock(0.9)
    return np.sin(2 * np.pi * (42 * t + 4 * (1 - np.exp(-t * 20)))) * np.exp(-t * 5) + 0.12 * band(rng.standard_normal(len(t)), 200, 2500) * np.exp(-t * 14)


def save(name: str, sound: np.ndarray) -> None:
    sound = np.atleast_2d(sound)
    sound = np.repeat(sound, 2, axis=0) if len(sound) == 1 else sound
    sound = sound / np.abs(sound).max() * 0.8
    data = (sound.T * 32767).astype("<i2").tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", str(RATE), "-ac", "2", "-i", "-", "-map_metadata", "-1",
                    "-c:a", "libvorbis", "-q:a", "4", str(OUT / name)], input=data, check=True)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for make in (calm, bright, drive):
        save(f"music-{make.__name__}.ogg", make())
    for make in (whoosh, pop, hit):
        save(f"{make.__name__}.ogg", make())
