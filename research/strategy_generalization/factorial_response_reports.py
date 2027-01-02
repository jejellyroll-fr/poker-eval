"""Render consistent CSV, Markdown and SVG from shared-size response evidence."""
import argparse
import csv
from html import escape
import io
import json
from fractions import Fraction as F
from pathlib import Path


def render(report):
    if report.get("schema") != "pe-factorial-shared-size-response/v1":
        raise ValueError("unsupported report")
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(("pair", "endpoint", "size", "contrast_chips", "gap_to_independent"))
    intervals = []
    for pair, endpoints in sorted(report["pairs"].items()):
        means = []
        for endpoint in ("minimum", "maximum"):
            data = endpoints[endpoint]
            values = []
            for size, row in sorted(data["sizes"].items(), key=lambda item: F(item[0])):
                value, gap = F(row["contrast_chips"]), F(row["gap_to_independent"])
                if gap < 0:
                    raise ValueError("negative bound gap")
                values.append(value)
                writer.writerow((pair, endpoint, size, str(value), str(gap)))
            if not values or sum(values) / len(values) != F(data["mean_contrast_chips"]):
                raise ValueError("size mean differs")
            means.append(F(data["mean_contrast_chips"]))
        if means[0] > means[1]:
            raise ValueError("reversed interval")
        intervals.append((pair, *means))
    if not intervals:
        raise ValueError("empty report")
    md = ["# Shared-response size intervals", "", "Development pairs. Values are mean bet-minus-check",
          "advantage contrasts in chips, with equal weight on each size.", "",
          "| Pair | Minimum | Maximum |", "| --- | ---: | ---: |"]
    md.extend(f"| {pair} | {lo} | {hi} |" for pair, lo, hi in intervals)
    md.append("")
    width, height = 800, 52 + 22 * len(intervals)
    # Emit only fixed SVG elements. Report labels are escaped as text.
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
           '<title>Shared-response mean contrast intervals in chips</title>',
           '<rect width="100%" height="100%" fill="white" />',
           '<text x="12" y="22" font-size="15">Mean contrast intervals (chips)</text>']
    low, high = min(x[1] for x in intervals), max(x[2] for x in intervals)
    span = high - low or F(1)
    for i, (pair, lo, hi) in enumerate(intervals):
        y = 44 + 22 * i
        def x(value):
            return f"{220 + float((value - low) / span) * 550:.3f}"
        svg.append(f'<text x="12" y="{y + 4}" font-size="11">{escape(pair, quote=False)}</text>')
        svg.append(f'<line x1="{x(lo)}" x2="{x(hi)}" y1="{y}" y2="{y}" stroke="#2463a5" stroke-width="3" />')
        for value in (lo, hi):
            svg.append(f'<circle cx="{x(value)}" cy="{y}" r="3" fill="#2463a5" />')
    return {"csv": stream.getvalue(), "md": "\n".join(md), "svg": "".join(svg) + "</svg>\n"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--prefix", type=Path, required=True)
    args = parser.parse_args()
    outputs = render(json.loads(args.input.read_text()))
    paths = {ext: Path(str(args.prefix) + "." + ext) for ext in outputs}
    if any(path.exists() for path in paths.values()):
        parser.error("output files must be new")
    for ext, path in paths.items():
        with path.open("x", encoding="utf-8", newline="") as output:
            output.write(outputs[ext])


if __name__ == "__main__":
    main()
