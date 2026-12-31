"""Deterministic offline schedule providers for DCFR and predictive CFR+."""

import hashlib
import io
import json
import math
import pickle  # nosec B403
import zipfile
from pathlib import Path

import numpy as np

UPSTREAM_COMMIT = "0e4de9b3015640b3abceb431a9ff45cb18bbcd75"
MODEL_SHA256 = "bf365b6f0be9d249b026f12778faab1f2114c9d6d6702e9c4bbf983f1636f93f"
TAUS = (1, 2, 5, 10, 20)


class _DoubleStorage:
    pass


def load_model(path):
    """Read only the pinned tensor archive using a restricted unpickler.

    No torch runtime or arbitrary pickle globals are accepted.
    """
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != MODEL_SHA256:
        raise ValueError("unexpected upstream model digest")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = [name for name in archive.namelist() if name.endswith("/data.pkl")]
        if len(names) != 1:
            raise ValueError("invalid tensor archive")
        prefix = names[0][:-len("data.pkl")]

        def rebuild(storage, offset, shape, strides, requires_grad, hooks):
            del requires_grad, hooks
            if len(shape) not in (1, 2) or offset != 0:
                raise ValueError("unsupported tensor view")
            array = np.frombuffer(storage, dtype="<f8")
            expected = (1,) if len(shape) == 1 else (shape[1], 1)
            if tuple(strides) != expected or array.size != math.prod(shape):
                raise ValueError("noncontiguous tensor")
            result = array.reshape(shape).copy()
            result.flags.writeable = False
            return result

        class Reader(pickle.Unpickler):
            def find_class(self, module, name):
                if (module, name) == ("collections", "OrderedDict"):
                    from collections import OrderedDict
                    return OrderedDict
                if (module, name) == ("torch", "DoubleStorage"):
                    return _DoubleStorage
                if (module, name) == ("torch._utils", "_rebuild_tensor_v2"):
                    return rebuild
                raise ValueError("unsupported pickle global")

            def persistent_load(self, item):
                if not (isinstance(item, tuple) and len(item) == 5 and
                        item[0] == "storage" and item[1] is _DoubleStorage and
                        item[3] == "cpu" and str(item[2]).isdigit()):
                    raise ValueError("invalid tensor storage")
                raw = archive.read(prefix + "data/" + str(item[2]))
                if len(raw) != 8 * item[4]:
                    raise ValueError("invalid tensor length")
                return raw

        weights = Reader(io.BytesIO(archive.read(names[0]))).load()
    return weights


def validate(algorithm, parameters):
    if algorithm == "dcfr":
        if len(parameters) != 3:
            raise ValueError("DCFR requires alpha, beta and gamma")
        alpha, beta, gamma = parameters
        if not (alpha >= 0 and gamma >= 0):
            raise ValueError("DCFR parameter outside research bounds")
    elif algorithm == "pcfr_plus":
        if len(parameters) != 1 or not parameters[0] >= 0:
            raise ValueError("PCFR+ requires a nonnegative gamma")
    else:
        raise ValueError("unsupported schedule algorithm")
    if not all(math.isfinite(x) for x in parameters):
        raise ValueError("nonfinite schedule")
    return tuple(parameters)


class Replay:
    """One entry per one-based solver iteration. No fallback on exhaustion."""
    def __init__(self, algorithm, entries, policy_id="explicit-schedule/v1",
                 upstream_commit=UPSTREAM_COMMIT):
        self.algorithm = algorithm
        self.policy_id = policy_id
        self.upstream_commit = upstream_commit
        self.entries = tuple(validate(algorithm, tuple(row)) for row in entries)
        if not self.entries:
            raise ValueError("empty replay")
        encoded = json.dumps([algorithm, policy_id, upstream_commit, self.entries],
                             separators=(",", ":"), allow_nan=False)
        self.identity = hashlib.sha256(encoded.encode()).hexdigest()

    def at(self, iteration):
        if type(iteration) is not int or not 1 <= iteration <= len(self.entries):
            raise ValueError("iteration outside replay")
        return self.entries[iteration - 1]

    def checkpoint(self, next_iteration):
        if type(next_iteration) is not int or not 1 <= next_iteration <= len(self.entries) + 1:
            raise ValueError("invalid replay cursor")
        return {"schema": "pe-schedule-replay-cursor/v1", "identity": self.identity,
                "policy_id": self.policy_id, "upstream_commit": self.upstream_commit,
                "next_iteration": next_iteration}

    def resume(self, checkpoint):
        if checkpoint != self.checkpoint(checkpoint.get("next_iteration")):
            raise ValueError("incompatible replay checkpoint")
        return checkpoint["next_iteration"]


class LearnedDCFR:
    """Frozen upstream ES network, F64 NumPy inference on public solver metrics."""
    identity = MODEL_SHA256

    def __init__(self, weights):
        self.weights = weights

    def action(self, iteration, horizon, log_conv, initial_log_conv):
        if not (1 <= iteration <= horizon and initial_log_conv > -12 and
                math.isfinite(log_conv) and math.isfinite(initial_log_conv)):
            raise ValueError("invalid observation")
        obs = np.array([(iteration - 1) / horizon,
                        (log_conv + 12) / (initial_log_conv + 12)], dtype=np.float64)
        def linear(x, layer):
            key = "policy.cfr_net." + layer
            return self.weights[key + ".weight"] @ x + self.weights[key + ".bias"]
        def elu(x):
            return np.maximum(x, 0) + np.expm1(np.minimum(x, 0))
        hidden = elu(linear(obs, "feature_model.0"))
        hidden = elu(linear(hidden, "feature_model.2"))
        abg = np.tanh(linear(hidden, "abg_model.0"))
        tau = int(np.argmax(linear(hidden, "tau_model.0")))
        params = validate("dcfr", (2.5 * abg[0] + 2.5,
                                    2.5 * abg[1] - 2.5,
                                    2.5 * abg[2] + 2.5))
        if not (0 <= params[0] <= 5 and -5 <= params[1] <= 0 and 0 <= params[2] <= 5):
            raise ValueError("learned action outside training bounds")
        return params, TAUS[tau]
