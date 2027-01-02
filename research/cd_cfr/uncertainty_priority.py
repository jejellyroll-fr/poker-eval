"""Bind the existing #258 work-priority scheduler for the bounded PLO study."""
import ctypes as C
import math


class Config(C.Structure):
    _fields_ = [("policy", C.c_int), ("min_visits", C.c_uint32), ("epsilon", C.c_double),
                ("buckets", C.c_uint32), ("bucket_ratio", C.c_double),
                ("aging_interval", C.c_uint64), ("assumed_stderr", C.c_double)]


class Item(C.Structure):
    _fields_ = [("best", C.c_double), ("second_best", C.c_double),
                ("best_stderr", C.c_double), ("second_stderr", C.c_double),
                ("visits", C.c_uint64), ("last_served", C.c_uint64), ("actions", C.c_uint32)]


class GapPriority:
    """Use #258's documented assumed-error fallback for exact observed gaps.

    This is a gap-based baseline. No sampling variance is estimated here.
    """
    def __init__(self, lib, minimum_visits=1, aging_interval=8):
        if not (type(minimum_visits) is int and type(aging_interval) is int and
                1 <= minimum_visits < 2**32 and 1 <= aging_interval < 2**64):
            raise ValueError("invalid priority coverage settings")
        lib.pe_work_priority_resolve.argtypes = [C.POINTER(Config), C.POINTER(Config)]
        lib.pe_work_priority_order.argtypes = [C.POINTER(Config), C.POINTER(Item), C.c_size_t,
                                               C.c_uint64, C.POINTER(C.c_size_t), C.c_size_t, C.c_void_p]
        self.lib, self.config = lib, Config()
        requested = Config(2, minimum_visits, 1e-9, 8, 2., aging_interval, 1.)
        if lib.pe_work_priority_resolve(C.byref(requested), C.byref(self.config)) != 0:
            raise RuntimeError("priority configuration rejected")

    def order(self, gaps, visits, last, epoch):
        count = len(gaps)
        def valid_gap(value):
            try:
                return type(value) in (int, float) and math.isfinite(value) and value >= 0
            except OverflowError:
                return False

        def uint64(value):
            return type(value) is int and 0 <= value < 2**64

        if (not count or len(visits) != count or len(last) != count or not uint64(epoch)
                or not all(valid_gap(g) for g in gaps) or not all(uint64(v) for v in visits)
                or not all(uint64(t) and t <= epoch for t in last)):
            raise ValueError("invalid priority observations")
        items = (Item * count)(*(Item(g, 0., 0., 0., v, t, 2) for g, v, t in zip(gaps, visits, last)))
        order = (C.c_size_t * count)()
        if self.lib.pe_work_priority_order(C.byref(self.config), items, count, epoch, order, count, None) != 0:
            raise RuntimeError("priority ordering failed")
        result = list(order)
        if sorted(result) != list(range(count)):
            raise RuntimeError("priority ordering is not a permutation")
        return result
