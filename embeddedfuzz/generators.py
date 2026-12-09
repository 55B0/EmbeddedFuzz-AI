"""Version 1 input strategies. Only public wire rules and normal seeds are used."""

import random
import struct


def frame(command, payload=b"", *, version=1, declared=None):
    length = len(payload) if declared is None else declared
    return struct.pack("<2sBBH", b"EF", version, command, length) + payload


CORPUS = (frame(1), frame(2, b"\x00"), frame(2, b"\x01"), frame(3, b"hello"))


def random_bytes(seed):
    rng = random.Random(seed)
    while True:
        yield rng.randbytes(rng.randint(0, 256))


def mutations(seed, corpus=CORPUS):
    rng = random.Random(seed)
    while True:
        data = bytearray(rng.choice(corpus))
        index = rng.randrange(len(data))
        operation = rng.choice(("flip", "delete", "insert", "replace"))
        if operation == "flip":
            data[index] ^= 1 << rng.randrange(8)
        elif operation == "delete":
            del data[index]
        elif operation == "insert":
            data.insert(rng.randrange(len(data) + 1), rng.randrange(256))
        else:
            data[index] = rng.randrange(256)
        yield bytes(data)


def boundaries():
    for size in (0, 1, 2, 63, 64, 65):
        yield frame(3, bytes(range(size)))
    for sensor in (0, 1, 2, 254, 255):
        yield frame(2, bytes([sensor]))
    for size in (0, 1, 2, 63, 64, 65, 255, 256, 65535):
        yield frame(3, b"x", declared=size)
    for size in range(7):
        yield frame(1)[:size]
    for size in (69, 70, 71, 255, 256):
        yield bytes(size)


def protocol_cases():
    for valid in CORPUS:
        yield valid
        yield valid[:-1]
        yield valid + b"\x00"
        yield b"XX" + valid[2:]
    for version in (0, 2, 255):
        yield frame(1, version=version)
    for command in (0, 1, 2, 3, 4, 255):
        for payload in (b"", b"\x02", b"ab", bytes(range(64))):
            yield frame(command, payload)


def candidates(strategy, seed):
    if strategy == "random":
        return random_bytes(seed)
    if strategy == "mutation":
        return mutations(seed)
    if strategy == "boundary":
        return boundaries()
    if strategy == "protocol":
        return protocol_cases()
    raise ValueError(f"Unknown strategy: {strategy}")
