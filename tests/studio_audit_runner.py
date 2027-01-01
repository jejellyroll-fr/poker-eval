#!/usr/bin/env python3
"""Record a bounded Studio solve without changing solver output.

Set PE_STUDIO_AUDIT_BINARY to the absolute solver path and
PE_STUDIO_AUDIT_DIR to a new directory. Use the script as the Studio driver.
For interactive cancellation use the native driver directly, since a forced
kill of a wrapper cannot forward a signal to its child.
"""
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    binary = Path(os.environ["PE_STUDIO_AUDIT_BINARY"]).resolve(strict=True)
    dest = Path(os.environ["PE_STUDIO_AUDIT_DIR"])
    dest.mkdir(parents=True, exist_ok=False)
    (dest / "argv.json").write_text(json.dumps(sys.argv[1:], indent=2) + "\n")
    with (dest / "solver.txt").open("xb") as log:
        proc = subprocess.Popen([str(binary), *sys.argv[1:]], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT)
        try:
            while chunk := os.read(proc.stdout.fileno(), 8192):
                log.write(chunk)
                log.flush()
                sys.stdout.buffer.write(chunk)
                sys.stdout.buffer.flush()
        finally:
            proc.stdout.close()
        return proc.wait()


if __name__ == "__main__":
    sys.exit(main())
