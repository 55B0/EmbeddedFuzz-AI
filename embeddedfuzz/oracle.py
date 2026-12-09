"""Expected wire responses for version 1, independent of the C executable."""

import struct


def expected_response(request: bytes) -> bytes:
    if len(request) < 6:
        return b"\x01\0\0"
    magic, version, command, length = struct.unpack_from("<2sBBH", request)
    payload = request[6:]
    if magic != b"EF" or length != len(payload) or length > 64:
        return b"\x01\0\0"
    if version != 1:
        return b"\x02\0\0"
    if command == 3:
        return struct.pack("<BH", 0, length) + payload
    if command == 1 and not payload:
        return bytes(3)
    if command == 2 and payload in (b"\x00", b"\x01"):
        return struct.pack("<BHH", 0, 2, (payload[0] + 1) * 100)
    if command in (1, 2):
        return b"\x04\0\0"
    return b"\x03\0\0"


def describe(response: bytes) -> str:
    if len(response) < 3:
        return f"incomplete response ({len(response)} bytes)"
    status, length = struct.unpack_from("<BH", response)
    names = ("success", "invalid frame", "unsupported version",
             "unsupported command", "invalid payload")
    label = names[status] if status < len(names) else f"unknown status {status}"
    if length != len(response) - 3:
        return f"{label}, declared {length} bytes but received {len(response) - 3}"
    return f"{label}, {length} data bytes"
