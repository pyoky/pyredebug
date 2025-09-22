# pyredebug

A minimal tracer for Python functions that outputs NDJSON traces of local variables.

## Installation

Clone the repository and ensure you have Python 3 installed.

## Usage

You can run pyredebug as a module from the command line:

```
python -m pyredebug <func> <outfile> [options]
```

- `<func>`: Function to run, specified as either:
  - Module-qualified name (e.g. `mymodule.myfunction`)
  - File path and function (e.g. `/path/to/script.py:main`)
- `<outfile>`: Path for NDJSON output (appends)

### Options

- `--trace-dir DIR` Only trace files under this directory
- `--funcs-to-trace FUNC ...` List of function names to trace
- `--line-by-line` Trace every executed line (default: function entry/exit)
- `--buffer-size N` Number of snapshots to buffer before writing to disk (default: 100)
- `--exclude-dirs DIR ...` List of directories to exclude from tracing
- `--hash-large` Hash large objects (DataFrames/ndarrays/dicts)
- `--args ARG ...` Positional arguments for the function
- `--kwargs KEY=VAL ...` Keyword arguments for the function

### Examples

Suppose you have a function `main` in `my_script.py`:

```python
def main(x, y):
    print(x + y)
```

Run with a module-qualified name:

```
python -m pyredebug my_script.main trace.ndjson --args 2 3
```

Or run directly from a file path:

```
python -m pyredebug ./my_script.py:main trace.ndjson --args 2 3
```

Both will trace the execution of `main` and write snapshots to `trace.ndjson`.

## Output Format

The output file is NDJSON, with each line representing a snapshot of local variables:

```
{"file": "...", "line": 42, "func": "main", "locals": {"x": 2, "y": 3}}
```

## Notes

- The function must be importable by module name or specified as a file path.
- Large objects (DataFrames, ndarrays, dicts) are hashed for compactness if `--hash-large` is set.
- Only the specified function and its local variables are traced unless you use `--funcs-to-trace` or `--trace-dir`.
