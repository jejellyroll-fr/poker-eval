"""Independent rational checks for the native adaptive precision controller."""
import ctypes as C
from fractions import Fraction
import math
import struct

F64, F32, FIXED16 = 0, 1, 3


class Block(C.Structure):
    _fields_ = [("precision", C.c_int), ("budget", C.c_double), ("bound", C.c_double),
                ("updates", C.c_uint64), ("promotions", C.c_uint64), ("demotions", C.c_uint64)]


class Result(C.Structure):
    _fields_ = [("precision", C.c_int), ("local", C.c_double), ("bound", C.c_double),
                ("robust", C.c_int), ("expected_precision", C.c_int), ("expected_updates", C.c_uint64)]


def bind(path):
    lib = C.CDLL(str(path))
    signatures = {
        "pe_adaptive_precision_block_init": ([C.POINTER(Block), C.c_double], C.c_int),
        "pe_adaptive_precision_block_plan": ([C.POINTER(Block), C.c_void_p, C.POINTER(C.c_double),
                                                C.c_size_t, C.c_size_t, C.POINTER(Result)], C.c_int),
        "pe_adaptive_precision_block_commit": ([C.POINTER(Block), C.POINTER(Result)], C.c_int),
    }
    for name, (args, ret) in signatures.items():
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = args, ret
    return lib


def binary32(value):
    return struct.unpack("=f", struct.pack("=f", value))[0]


def round_away(value):
    x = Fraction(value)
    return (1 if x >= 0 else -1) * ((abs(x).numerator * 2 + abs(x).denominator) //
                                     (2 * abs(x).denominator))


def decode(values, precision):
    """Reconstruct the declared representation without calling native code."""
    if precision == F64:
        return list(values)
    try:
        if precision == F32:
            result = [binary32(v) for v in values]
        elif precision == FIXED16:
            maximum = max(map(abs, values))
            if maximum == 0:
                return list(values)
            scale = binary32(maximum / 32767)
            if not math.isfinite(scale) or scale <= 0:
                raise ValueError("unrepresentable scale")
            integers = [round_away(v / scale) for v in values]
            if any(abs(q) > 32767 for q in integers):
                raise ValueError("fixed16 saturation")
            result = [q * scale for q in integers]
        else:
            raise ValueError("unknown precision")
    except (OverflowError, ZeroDivisionError) as error:
        raise ValueError("unrepresentable encoding") from error
    if not all(map(math.isfinite, result)):
        raise ValueError("nonfinite encoding")
    return result


def audit(values, actions, combos, previous, result):
    """Verify advertised bounds against exact differences of binary values."""
    if len(values) != actions * combos or not all(map(math.isfinite, values)):
        raise ValueError("invalid input")
    if not all(map(math.isfinite, (result.local, result.bound))) or result.local < 0:
        raise ValueError("invalid bound")
    decoded = decode(values, result.precision)
    error = max(abs(Fraction(a) - Fraction(b)) for a, b in zip(values, decoded))
    if error > Fraction(result.local):
        raise ValueError("local bound underestimates encoding error")
    if Fraction(result.bound) < Fraction(previous.bound) + Fraction(result.local):
        raise ValueError("accumulated bound underestimates local error")
    if result.bound > previous.budget:
        raise ValueError("budget exceeded")
    if result.precision != F64 and actions > 1:
        for combo in range(combos):
            scores = sorted((Fraction(values[a * combos + combo]) for a in range(actions)), reverse=True)
            if scores[0] - scores[1] <= 2 * Fraction(result.bound):
                raise ValueError("reduced precision with ambiguous ordering")
    return error
