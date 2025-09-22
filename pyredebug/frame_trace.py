# trace_ndjson.py
import sys
import os
import json
import atexit
import hashlib
import pickle
from collections import deque
from typing import Any

# Optional imports - tracer will work if pandas/numpy aren't present, but
# DataFrame/ndarray special handling requires them.
try:
    import pandas as pd
except Exception:
    pd = None

try:
    import numpy as np
except Exception:
    np = None

# ---------- Configuration globals used by run_and_dump ----------
_trace_file = None
_base_dir = None
_exclude_dirs = []
_whitelist_funcs = set()
_trace_lines = True
_buffer = []
_buffer_size = 100
_prev_snapshots = {}  # (filename, func_name) -> last snapshot
_hash_large = True
_flush_on_write = False  # if True, flush file after each write (safer, slower)
# ---------------------------------------------------------------


def _md5_bytes(b: bytes) -> str:
    return hashlib.md5(b).hexdigest()


def _hash_bytes_prefixed(prefix: str, b: bytes) -> str:
    return f"md5:{prefix}:{_md5_bytes(b)}"


# Deterministic-ish DataFrame hashing
def _hash_dataframe(df) -> str:
    if pd is None:
        # pandas not available, fallback to pickle
        return "md5:pickle:" + _md5_bytes(
            pickle.dumps(df, protocol=pickle.HIGHEST_PROTOCOL)
        )
    try:
        # faster deterministic row-level hashing where available
        row_hashes = pd.util.hash_pandas_object(df, index=False).values
        return _hash_bytes_prefixed("pd_rows", row_hashes.tobytes())
    except Exception:
        # fallback to CSV bytes
        try:
            b = df.to_csv(index=False).encode("utf-8")
            return _hash_bytes_prefixed("pd_csv", b)
        except Exception:
            return "md5:pickle:" + _md5_bytes(
                pickle.dumps(df, protocol=pickle.HIGHEST_PROTOCOL)
            )


def _hash_series(s) -> str:
    if pd is None:
        return _hash_bytes_prefixed(
            "pickle", pickle.dumps(s, protocol=pickle.HIGHEST_PROTOCOL)
        )
    try:
        return _hash_dataframe(s.to_frame())
    except Exception:
        return "md5:pickle:" + _md5_bytes(
            pickle.dumps(s, protocol=pickle.HIGHEST_PROTOCOL)
        )


def _hash_ndarray(arr) -> str:
    if np is None:
        return "md5:pickle:" + _md5_bytes(
            pickle.dumps(arr, protocol=pickle.HIGHEST_PROTOCOL)
        )
    try:
        a = np.ascontiguousarray(arr)
        return _hash_bytes_prefixed("nd", a.tobytes())
    except Exception:
        return "md5:pickle:" + _md5_bytes(
            pickle.dumps(arr, protocol=pickle.HIGHEST_PROTOCOL)
        )


def _hash_dict_canonical(d: dict) -> str:
    # Try a canonical JSON dump, fall back to pickle (pickle handles cycles)
    def default(o):
        try:
            return json.loads(json.dumps(o, default=str))
        except Exception:
            return repr(o)

    try:
        canon = json.dumps(d, sort_keys=True, default=default, separators=(",", ":"))
        return _hash_bytes_prefixed("dict_json", canon.encode("utf-8"))
    except Exception:
        # fallback to pickle bytes (handles circular refs)【1】【4】
        return "md5:pickle:" + _md5_bytes(
            pickle.dumps(d, protocol=pickle.HIGHEST_PROTOCOL)
        )


def safe_hash(obj: Any) -> str:
    """
    Produce a compact deterministic-ish string for `obj`.
    - DataFrames/Series/ndarrays/dicts get special handling (hashes).
    - Otherwise try JSON serialization, then fall back to pickle.dumps
      (pickle supports circular references)【1】.
    - This function never raises; last-resort is repr-based hash.
    """
    try:
        # pandas types
        if pd is not None:
            if isinstance(obj, pd.DataFrame):
                return _hash_dataframe(obj)
            if isinstance(obj, pd.Series):
                return _hash_series(obj)

        if np is not None and isinstance(obj, np.ndarray):
            return _hash_ndarray(obj)

        if isinstance(obj, dict):
            return _hash_dict_canonical(obj)

        # Common JSON-serializable primitives/containers
        try:
            # Quick test: can json encode it?
            json.dumps(obj)
            # Use sorted JSON representation for determinism if possible:
            try:
                canon = json.dumps(
                    obj, sort_keys=True, separators=(",", ":"), default=str
                )
                return _hash_bytes_prefixed("json", canon.encode("utf-8"))
            except Exception:
                return _hash_bytes_prefixed(
                    "json", json.dumps(obj, default=str).encode("utf-8")
                )
        except Exception:
            # fallback: pickle (safe for circular refs)【1】【2】
            return "md5:pickle:" + _md5_bytes(
                pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL)
            )

    except Exception:
        # last-resort
        try:
            return "md5:repr:" + _md5_bytes(repr(obj).encode("utf-8"))
        except Exception:
            return "md5:unserializable"


def _should_skip_file(filename: str) -> bool:
    # ignore <frozen ...> and <string> frames and other angle-bracket names
    if filename.startswith("<") and filename.endswith(">"):
        return True
    fn = os.path.abspath(filename) if os.path.exists(filename) else filename
    if _base_dir and isinstance(fn, str):
        # If filename is not an absolute path (e.g. "<string>") above filtered it out
        try:
            if not str(fn).startswith(_base_dir):
                return True
        except Exception:
            return True
    # exclude dirs
    for ex in _exclude_dirs:
        try:
            if isinstance(fn, str) and fn.startswith(ex):
                return True
        except Exception:
            continue
    return False


def _snapshot_from_frame(frame) -> dict:
    """Create a snapshot of frame.f_locals with safe hashing/serialization."""
    snap = {}
    for k, v in frame.f_locals.items():
        try:
            if _hash_large and (
                pd is not None
                and isinstance(v, (pd.DataFrame, pd.Series))
                or (np is not None and isinstance(v, np.ndarray))
                or isinstance(v, dict)
            ):
                snap[k] = safe_hash(v)
            else:
                # try JSON-serializable value, else repr
                try:
                    json.dumps(v)
                    snap[k] = v
                except Exception:
                    snap[k] = safe_hash(v)
        except Exception:
            snap[k] = "UNSERIALIZABLE"
    return snap


def _write_buffered():
    global _buffer
    if not _buffer or not _trace_file:
        _buffer = []
        return
    try:
        with open(_trace_file, "a") as f:
            for entry in _buffer:
                f.write(json.dumps(entry, default=str, separators=(",", ":")) + "\n")
            if _flush_on_write:
                f.flush()
    except Exception as e:
        # best-effort: print warning but don't crash trace
        print(f"trace_ndjson: write error: {e}", file=sys.stderr)
    _buffer = []


@atexit.register
def _flush_at_exit():
    _write_buffered()


def _maybe_emit_snapshot(filename: str, lineno: int, func_name: str, snapshot: dict):
    key = (filename, func_name)
    # diff-only: skip identical snapshots
    last = _prev_snapshots.get(key)
    if last == snapshot:
        return
    _prev_snapshots[key] = snapshot
    entry = {"file": filename, "line": lineno, "func": func_name, "locals": snapshot}
    _buffer.append(entry)
    if len(_buffer) >= _buffer_size:
        _write_buffered()


def tracer(frame, event, arg):
    # Only consider relevant events based on _trace_lines flag
    try:
        filename = frame.f_code.co_filename
    except Exception:
        return tracer

    # Normalize filename where possible
    try:
        abspath = os.path.abspath(filename)
    except Exception:
        abspath = filename

    if _should_skip_file(abspath):
        return tracer

    func_name = frame.f_code.co_name
    # function whitelist: if set, only trace those functions
    if _whitelist_funcs and func_name not in _whitelist_funcs:
        return tracer

    # Decide whether to capture based on line-by-line vs function-level modes
    if _trace_lines:
        if event != "line":
            return tracer
        lineno = frame.f_lineno
        snap = _snapshot_from_frame(frame)
        _maybe_emit_snapshot(abspath, lineno, func_name, snap)
        return tracer
    else:
        # function-level tracing: capture on call and return events
        if event not in ("call", "return"):
            return tracer
        lineno = frame.f_lineno
        snap = _snapshot_from_frame(frame)
        _maybe_emit_snapshot(abspath, lineno, func_name, snap)
        return tracer
