import os
import sys
import argparse
from .frame_trace import tracer


def run_and_dump(
    func,
    outfile: str,
    trace_dir: str = None,
    funcs_to_trace=None,
    line_by_line: bool = True,
    buffer_size: int = 100,
    exclude_dirs=None,
    hash_large: bool = True,
    *args,
    **kwargs,
):
    from .frame_trace import tracer, _write_buffered

    """
    Run func(*args, **kwargs) under the tracer, dump NDJSON to outfile.

    Args:
      - func: callable to run
      - outfile: path for NDJSON output (appends)
      - trace_dir: only trace files under this directory (optional)
      - funcs_to_trace: list of function names to trace (optional)
      - line_by_line: if True trace every executed line; if False trace only function entry/exit
      - buffer_size: number of snapshots to buffer before writing to disk
      - exclude_dirs: list of directories (absolute or relative to trace_dir) to exclude
      - hash_large: if True, hash large objects (DataFrames/ndarrays/dicts)
      - *args, **kwargs: passed to func
    """
    import os
    import sys
    import argparse

    _trace_file = outfile
    _base_dir = os.path.abspath(trace_dir) if trace_dir else None
    _whitelist_funcs = set(funcs_to_trace or [])
    _trace_lines = bool(line_by_line)
    _buffer_size = int(buffer_size or 100)
    _hash_large = bool(hash_large)
    _exclude_dirs = [os.path.abspath(e) for e in (exclude_dirs or [])]

    # ensure trace file exists (create empty)
    try:
        open(_trace_file, "a").close()
    except Exception as e:
        raise RuntimeError(f"Cannot open trace file {outfile}: {e}")

        # start tracer
        sys.settrace(tracer)
        try:
            if args is None:
                args = []
            if kwargs is None:
                kwargs = {}
            return func(*args, **kwargs)
        finally:
            # stop tracing and flush remaining events
            sys.settrace(None)
            _write_buffered()


# --- pyredebug CLI entry point for python -m pyredebug ---


def main():
    parser = argparse.ArgumentParser(
        description="Run a function under pyredebug tracer and dump NDJSON trace."
    )
    parser.add_argument(
        "func", type=str, help="Module-qualified function to run (e.g. mymod.mymain)"
    )
    parser.add_argument("outfile", type=str, help="Path for NDJSON output (appends)")
    parser.add_argument(
        "--trace-dir",
        type=str,
        default=None,
        help="Only trace files under this directory",
    )
    parser.add_argument(
        "--funcs-to-trace",
        type=str,
        nargs="*",
        default=None,
        help="List of function names to trace",
    )
    parser.add_argument(
        "--line-by-line",
        action="store_true",
        help="Trace every executed line (default: function entry/exit)",
    )
    parser.add_argument(
        "--buffer-size",
        type=int,
        default=100,
        help="Number of snapshots to buffer before writing to disk",
    )
    parser.add_argument(
        "--exclude-dirs",
        type=str,
        nargs="*",
        default=None,
        help="List of directories to exclude from tracing",
    )
    parser.add_argument(
        "--hash-large",
        action="store_true",
        help="Hash large objects (DataFrames/ndarrays/dicts)",
    )
    parser.add_argument(
        "--args",
        type=str,
        nargs="*",
        default=[],
        help="Positional arguments for the function",
    )
    parser.add_argument(
        "--kwargs",
        type=str,
        nargs="*",
        default=[],
        help="Keyword arguments for the function (key=value)",
    )
    args = parser.parse_args()

    # Dynamically import the function
    import importlib.util
    import types

    func = None
    if ":" in args.func:
        # Format: /path/to/script.py:funcname
        mod_path, func_name = args.func.split(":", 1)
        mod_path = os.path.abspath(mod_path)
        mod_name = os.path.splitext(os.path.basename(mod_path))[0]
        spec = importlib.util.spec_from_file_location(mod_name, mod_path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = mod
        spec.loader.exec_module(mod)
        func = getattr(mod, func_name)
    else:
        # Format: mymod.main
        mod_name, func_name = args.func.rsplit(".", 1)
        mod = __import__(mod_name, fromlist=[func_name])
        func = getattr(mod, func_name)

    # Parse positional and keyword arguments
    func_args = args.args
    func_kwargs = {}
    for kv in args.kwargs:
        if "=" in kv:
            k, v = kv.split("=", 1)
            func_kwargs[k] = v
        else:
            func_kwargs[kv] = True

        run_and_dump(
            func=func,
            outfile=args.outfile,
            trace_dir=args.trace_dir,
            funcs_to_trace=args.funcs_to_trace,
            line_by_line=args.line_by_line,
            buffer_size=args.buffer_size,
            exclude_dirs=args.exclude_dirs,
            hash_large=args.hash_large,
            args=func_args,
            kwargs=func_kwargs,
        )


if __name__ == "__main__":
    main()
