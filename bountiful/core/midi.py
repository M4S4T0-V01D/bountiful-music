"""Standard MIDI file writer, byte-compatible with the hand-rolled writers in skyport.py and the singles.

Events are (tick, priority, message). Within a tick they are ordered by priority (0 meta/controllers, 1 note-off,
2 note-on) and otherwise keep their insertion order, so a note that ends where the next one starts is released
first.
"""
from __future__ import annotations

import struct
from collections.abc import Iterable, Sequence

Event = tuple[int, int, bytes]


def vlq(n: int) -> bytes:
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


def track(events: Iterable[Event], running_status: bool = False, end: int | None = None) -> bytes:
    """one MTrk chunk; events are sorted (stably) by tick, then priority. running_status leaves out a channel
    message's status byte when it repeats (as mido writes); end is the end-of-track tick (default: the last event)"""
    body, last, status = bytearray(), 0, None
    for tick, _prio, msg in sorted(events, key=lambda e: (e[0], e[1])):
        body += vlq(tick - last)
        if running_status and msg[0] == status:
            body += msg[1:]
        else:
            body += msg
        status = msg[0] if msg[0] < 0xF0 else None
        last = tick
    body += vlq(max(0, (end or 0) - last)) + b"\xff\x2f\x00"
    return b"MTrk" + struct.pack(">I", len(body)) + bytes(body)


def smf(tracks: Sequence[bytes], ppq: int) -> bytes:
    """a format-1 file from MTrk chunks"""
    return b"MThd" + struct.pack(">IHHH", 6, 1, len(tracks), ppq) + b"".join(tracks)


def tempo_track(bpm: float, ppq: int, meters: Sequence[tuple[float, int]] = ((0.0, 4),)) -> bytes:
    """tempo at tick 0, then a time signature (numerator/4) at each (beat, numerator) where the meter changes"""
    ev: list[Event] = [(0, 0, b"\xff\x51\x03" + int(60e6 / bpm).to_bytes(3, "big"))]
    meter = None
    for beat, num in meters:
        if num != meter:
            ev.append((int(beat * ppq), 0, bytes([0xFF, 0x58, 4, num, 2, 24, 8])))
            meter = num
    return track(ev)


def tempo_track_ticks(tempos: Sequence[Sequence[int]], meters: Sequence[Sequence[int]] = ((0, 4, 4),),
                      extra: Iterable[tuple[int, bytes]] = (), **encoding) -> bytes:
    """the conductor track from ticks: any other raw meta events (a song title, markers), (tick, microseconds per
    beat) tempos and (tick, numerator, denominator[, clocks per click, 32nds per quarter]) meters, in that order
    within a tick"""
    ev: list[Event] = [(t, 0, bytes(msg)) for t, msg in extra]
    ev += [(t, 0, b"\xff\x51\x03" + int(us).to_bytes(3, "big")) for t, us in tempos]
    for t, num, den, *rest in meters:
        cc, bb = rest if rest else (24, 8)
        ev.append((t, 0, bytes([0xFF, 0x58, 4, num, den.bit_length() - 1, cc, bb])))
    return track(ev, **encoding)


def channel_message(msg: Sequence[int], channel: int) -> bytes:
    """a message stored without its channel (status high nibble + data) on a channel; meta and sysex stay raw"""
    if msg[0] >= 0xF0:
        return bytes(msg)
    return bytes([msg[0] | channel]) + bytes(msg[1:])


def part_track_ticks(name: str | None, channel: int, program: int | None, notes: Iterable[Sequence[int]],
                     controllers: Iterable[Sequence] = (),
                     bank: int | None = 0, volume: int | None = 100, reverb: int | None = 0,
                     chorus: int | None = 0, **encoding) -> bytes:
    """one instrument part from ticks: name, bank, program, volume, reverb and chorus sends at tick 0, then its
    controllers (tick, message without channel[, channel]) and notes (on tick, off tick, pitch, velocity[, channel]);
    the optional channel is for the odd event that is not on the part's channel. A header value of None is left
    out (imported files that never set it). encoding goes to track() (running_status, end)."""
    ch = channel
    head = [bytes([0xFF, 0x03]) + vlq(len(name.encode())) + name.encode() if name is not None else None,
            bytes([0xB0 | ch, 0, bank]) if bank is not None else None,
            bytes([0xC0 | ch, program]) if program is not None else None,
            bytes([0xB0 | ch, 7, volume]) if volume is not None else None,
            bytes([0xB0 | ch, 91, reverb]) if reverb is not None else None,
            bytes([0xB0 | ch, 93, chorus]) if chorus is not None else None]
    ev: list[Event] = [(0, 0, m) for m in head if m is not None]
    for tick, msg, *rest in controllers:
        ev.append((tick, 0, channel_message(msg, rest[0] if rest else ch)))
    for on, off, p, vel, *rest in notes:
        c = rest[0] if rest else ch
        ev.append((on, 2, bytes([0x90 | c, p, vel])))
        ev.append((off, 1, bytes([0x80 | c, p, 0])))
    return track(ev, **encoding)


def part_track(name: str, channel: int, program: int, ppq: int,
               notes: Iterable[Sequence], controllers: Iterable[tuple[float, Sequence[int]]] = (),
               bank: int = 0, volume: int = 100, reverb: int = 0, chorus: int = 0) -> bytes:
    """one instrument part: name, bank, program, volume, reverb and chorus sends at tick 0, then its controllers
    (beat, status-without-channel + data) and notes (start beat, length in beats, pitch, velocity)"""
    return part_track_ticks(name, channel, program, to_ticks(notes, ppq),
                            [(int(beat * ppq), msg) for beat, msg in controllers], bank, volume, reverb, chorus)


def to_ticks(notes: Iterable[Sequence], ppq: int) -> list[list[int]]:
    """(start beat, length in beats, pitch, velocity) notes as [on tick, off tick, pitch, velocity], rounded the
    way the writers always have (int() of the start and of the end beat)"""
    return [[int(start * ppq), int((start + dur) * ppq), p, vel] for start, dur, p, vel in notes]


# --- reading -------------------------------------------------------------------------------------------------

_DATA_LEN = {0x80: 2, 0x90: 2, 0xA0: 2, 0xB0: 2, 0xC0: 1, 0xD0: 1, 0xE0: 2}


def _read_vlq(data: bytes, i: int) -> tuple[int, int]:
    n = 0
    while True:
        b = data[i]
        i += 1
        n = (n << 7) | (b & 0x7F)
        if not b & 0x80:
            return n, i


def read(data: bytes) -> dict:
    """a standard MIDI file as {"format", "ppq", "tracks": [[(tick, message bytes), ...], ...], "ends": [end-of-track
    tick per track], "running_status": whether any message relied on it}. Running status is expanded, so every
    message carries its status byte. SMPTE time division is refused."""
    if data[:4] != b"MThd":
        raise ValueError("not a standard MIDI file")
    hlen, fmt, ntrk, div = struct.unpack(">IHHH", data[4:14])
    if div & 0x8000:
        raise ValueError("SMPTE time division is not supported")
    i, tracks, ends, running = 8 + hlen, [], [], False
    while len(tracks) < ntrk and i + 8 <= len(data):
        kind, size = data[i:i + 4], struct.unpack(">I", data[i + 4:i + 8])[0]
        i += 8
        end = i + size
        if kind != b"MTrk":
            i = end
            continue
        ev, tick, status = [], 0, 0
        while i < end:
            delta, i = _read_vlq(data, i)
            tick += delta
            b = data[i]
            if b == 0xFF:
                ln, j = _read_vlq(data, i + 2)
                msg, i = data[i:j + ln], j + ln
                if msg[1] == 0x2F:
                    ends.append(tick)
                    break
            elif b in (0xF0, 0xF7):
                ln, j = _read_vlq(data, i + 1)
                msg, i = data[i:j + ln], j + ln
            else:
                if b & 0x80:
                    status, i = b, i + 1
                elif not status:
                    raise ValueError(f"data byte without a status at byte {i}")
                else:
                    running = True
                n = _DATA_LEN[status & 0xF0]
                msg, i = bytes([status]) + data[i:i + n], i + n
            ev.append((tick, bytes(msg)))
        tracks.append(ev)
        if len(ends) < len(tracks):
            ends.append(tick)
        i = end
    return {"format": fmt, "ppq": div, "tracks": tracks, "ends": ends, "running_status": running}
