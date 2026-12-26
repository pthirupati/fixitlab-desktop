"""Runs inside the WebAssembly Python: behave like ``python -I -B <script | -c code> args``."""
import os
import runpy
import sys
import traceback

os.chdir("/work")

# WASI has no sockets, so asyncio's event loop cannot make its self-pipe. Only other threads use it, and there are none.
from asyncio import selector_events  # noqa: E402

selector_events.BaseSelectorEventLoop._make_self_pipe = lambda self: None
selector_events.BaseSelectorEventLoop._close_self_pipe = lambda self: None
selector_events.BaseSelectorEventLoop._write_to_self = lambda self: None

# This Python is built without OpenSSL, so it has no PBKDF2. This is RFC 8018's, on the built-in hashes.
# scrypt is left out: written in Python it would take minutes per password.
import hashlib  # noqa: E402


def pbkdf2_hmac(hash_name, password, salt, iterations, dklen=None):
    if iterations < 1:
        raise ValueError("iteration value must be greater than 0.")
    # HMAC by hand: the two keyed states are made once and copied for every round.
    key, probe = bytes(password), hashlib.new(hash_name)
    if len(key) > probe.block_size:
        key = hashlib.new(hash_name, key).digest()
    key = key.ljust(probe.block_size, b"\0")
    inner = hashlib.new(hash_name, bytes(k ^ 0x36 for k in key))
    outer = hashlib.new(hash_name, bytes(k ^ 0x5C for k in key))
    size = probe.digest_size
    dklen = size if dklen is None else dklen
    if dklen < 1:
        raise ValueError("key length must be greater than 0.")

    def prf(data):
        i, o = inner.copy(), outer.copy()
        i.update(data)
        o.update(i.digest())
        return o.digest()

    out, block = b"", 1
    while len(out) < dklen:
        u = prf(bytes(salt) + block.to_bytes(4, "big"))
        total = int.from_bytes(u, "big")
        for _ in range(iterations - 1):
            u = prf(u)
            total ^= int.from_bytes(u, "big")
        out += total.to_bytes(size, "big")
        block += 1
    return out[:dklen]


if not hasattr(hashlib, "pbkdf2_hmac"):
    hashlib.pbkdf2_hmac = pbkdf2_hmac

args = sys.argv[1:]
try:
    if args[0] == "-c":
        sys.argv = ["-c", *args[2:]]
        exec(compile(args[1], "<string>", "exec"), {"__name__": "__main__"})
    else:
        sys.argv = args
        runpy.run_path(args[0], run_name="__main__")
except SystemExit:
    raise
except BaseException:
    kind, value, trace = sys.exc_info()
    while trace and trace.tb_frame.f_code.co_filename.startswith(("/boot/", "<frozen runpy>")):
        trace = trace.tb_next  # this file's own frames are not the learner's
    traceback.print_exception(kind, value, trace)
    sys.exit(1)
