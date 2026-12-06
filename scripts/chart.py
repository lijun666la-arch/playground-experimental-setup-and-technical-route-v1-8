"""Draw editable line, scatter, or grouped bar charts directly from numeric CSV columns."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
from xml.etree import ElementTree as ET

from draw import element, estimated_width, label, numeric, require, require_fit

COLORS = ("#087a74", "#604ca2", "#a24c26", "#2b527b", "#8a3f67", "#526b2e")
DASHES = ("", "9 4", "3 4", "12 4 2 4", "5 3", "2 3")


def scalar(text, location):
    raw = text.strip()
    if raw.lower() in ("", "na", "n/a", "nan"):
        return None
    value = float(raw)
    require(numeric(value), f"{location}: expected a finite number")
    return value


def read_data(source, x_field, series, key_field, categorical=False):
    with source.open(encoding="utf-8-sig", newline="") as handle:
        table = csv.DictReader(handle)
        names = table.fieldnames or []
        require(len(set(names)) == len(names), "duplicate CSV header")
        require({x_field, *series, *([key_field] if key_field else [])} <= set(names),
                "missing CSV column")
        rows = []
        keys = set()
        for row in table:
            number = table.line_num
            require(None not in row and None not in row.values(), f"CSV line {number}: invalid width")
            key = row[key_field] if key_field else str(number)
            require(key.strip() and key not in keys, f"CSV line {number}: missing or duplicate row key")
            keys.add(key)
            x = (row[x_field].strip() or None) if categorical else scalar(row[x_field], f"line {number} {x_field}")
            ys = [scalar(row[field], f"line {number} {field}") for field in series]
            rows.append((key, number, x, ys))
    require(rows, "CSV contains no data rows")
    return rows


def limits(values, explicit):
    low, high = (float(value) for value in explicit) if explicit else (min(values), max(values))
    if explicit:
        require(numeric(low) and numeric(high) and low < high, "axis bounds must increase")
        require(all(low <= value <= high for value in values), "axis bounds omit real data")
        return low, high
    padding = 0.04 * (high - low) if high != low else 0.05 * max(1, abs(low))
    return low - padding, high + padding



def tick_step(low, high):
    raw_step = (high-low)/5
    require(raw_step > 0, "axis range is too small")
    base = 10**math.floor(math.log10(raw_step))
    require(base > 0, "axis range is too small")
    return next(base * multiplier for multiplier in (1, 2, 2.5, 5, 10)
                if base * multiplier >= raw_step)


def ticks(low, high):
    step = tick_step(low, high)
    return [i * step for i in range(math.ceil(low/step-1e-10), math.floor(high/step+1e-10)+1)]

def render(spec, rows):
    series = spec["series"]
    require(isinstance(series, list) and 1 <= len(series) <= len(COLORS),
            "provide one to six series")
    mode = spec.get("kind", "line")
    require(mode in ("line", "scatter", "bar"), "kind must be line, scatter, or bar")
    categories = []
    if mode == "bar":
        categories = [x for _, _, x, _ in rows if x is not None]
        require(len(categories) == len(set(categories)), "duplicate bar category; supply unique categories without aggregation")
        require(not spec.get("x_bounds"), "x_bounds are inapplicable to categorical bars")
    if mode == "line":
        xs = [x for _, _, x, _ in rows if x is not None]
        require(all(a <= b for a, b in zip(xs, xs[1:])), "line chart x has descending values")
    plotted = [[(x, ys[i]) for _, _, x, ys in rows if x is not None and ys[i] is not None]
               for i in range(len(series))]
    require(all(plotted), "each series must contain actual paired values")
    all_points = [point for points in plotted for point in points]
    xlo, xhi = ((0, len(categories)) if categories else
                limits([p[0] for p in all_points], spec.get("x_bounds")))
    values = [p[1] for p in all_points] + ([0.0] if categories else [])
    ylo, yhi = limits(values, spec.get("y_bounds"))
    if categories and not spec.get("y_bounds"):
        step = tick_step(ylo, yhi)
        ylo = 0.0 if min(values) == 0 else step * math.floor(ylo / step)
        yhi = 0.0 if max(values) == 0 and min(values) < 0 else step * math.ceil(yhi / step)
    require(all(numeric(n) for n in (xlo, xhi, ylo, yhi, xhi-xlo, yhi-ylo)),
            "axis range is too large")
    show_missing = bool(categories and any(x is not None and any(y is None for y in values)
                                           for _, _, x, values in rows))
    w, h = 900, 528 if show_missing else 500
    plot_width = 572
    if categories:
        slot = max(38, max(estimated_width(category, 13) for category in categories) + 16,
                   12 * len(series))
        plot_width = max(plot_width, math.ceil(slot * len(categories)))
        require(plot_width <= 6500, "bar labels exceed canvas budget; use short labels or separate panels")
        w = plot_width + 328
    left, right, top, bottom = 104, 104 + plot_width, 88, 401
    require_fit(spec["title"], 26, w-76, "title")
    require_fit(spec["x_label"], 17, plot_width, "x axis")
    require_fit(spec["y_label"], 17, bottom-top, "y axis")
    for item in series:
        require_fit(item["label"], 14, 145, "legend")
    category_index = {category: i+.5 for i, category in enumerate(categories)}
    bar_width = (plot_width/len(categories)*.75/len(series)) if categories else 0
    xs = lambda x: left + (right-left) * (x-xlo)/(xhi-xlo)
    ys = lambda y: bottom - (bottom-top) * (y-ylo)/(yhi-ylo)
    root = ET.Element("svg", {"xmlns":"http://www.w3.org/2000/svg", "width":str(w),
                             "height":str(h), "viewBox":f"0 0 {w} {h}",
                             "font-family":spec.get("font", "Noto Sans CJK SC, Arial, sans-serif")})
    element(root, "title").text = spec["title"]
    element(root, "rect", width=w, height=h, fill="#ffffff")
    label(root, spec["title"], 38, 49, 26, "start", weight=700)
    axes = element(root, "g", id="axes")
    x_ticks = (list(category_index.items()) if categories
               else [(f"{value:.5g}", value) for value in ticks(xlo, xhi)])
    for text, x in x_ticks:
        element(axes, "line", x1=xs(x), y1=bottom, x2=xs(x), y2=bottom+5, stroke="#46677e")
        label(axes, text, xs(x), bottom+24, 13)
    for y in ticks(ylo, yhi):
        element(axes, "line", x1=left, y1=ys(y), x2=right, y2=ys(y), stroke="#e0e8ed")
        label(axes, f"{y:.5g}", left-9, ys(y)+5, 13)
    element(axes, "path", d=f"M {left},{top} V {bottom} H {right}", stroke="#46677e", fill="none")
    missing_y = bottom + 49
    label(axes, spec["x_label"], (left+right)/2, 495 if show_missing else 465)
    if categories:
        label(root, "○  零值" if not show_missing else "○  零值     ×  缺失",
              right+24, top+25+30*len(series), 13, "start")
    if show_missing:
        element(axes, "line", x1=left, y1=missing_y+12, x2=right, y2=missing_y+12, stroke="#e0e8ed")
    label(axes, spec["y_label"], 26, (top+bottom)/2).set("transform", f"rotate(-90 26 {(top+bottom)/2})")
    if categories and ylo < 0 < yhi:
        element(axes, "line", x1=left, y1=ys(0), x2=right, y2=ys(0), stroke="#46677e")
    for i, item in enumerate(series):
        color = COLORS[i]
        group = element(root, "g", id=f"series-{i+1}", data_column=item["column"])
        path = []
        command = "M"
        for key, number, x, values in rows:
            y = values[i]
            if x is None or y is None:
                command = "M"
                if categories and x is not None:
                    center = xs(category_index[x]) + (i - (len(series)-1)/2) * bar_width
                    mark = label(group, "×", center, missing_y, 15, color=color, weight=700)
                    mark.attrib.update({"data-missing-row":key,"data-csv-line":str(number),"data-x":x})
                continue
            data = dict(fill=color, data_row=key, data_csv_line=number, data_x=x, data_y=y)
            if categories:
                center = xs(category_index[x]) + (i - (len(series)-1)/2) * bar_width
                zero, value = ys(0), ys(y)
                rect_x = center - bar_width*.44
                if y == 0:
                    data["fill"] = "#fff"
                    element(group, "circle", cx=center, cy=zero, r=4.25, stroke=color,
                            stroke_width=2, **data)
                else:
                    element(group, "rect", x=rect_x, y=min(zero,value), width=bar_width*.88,
                            height=abs(zero-value), **data)
            else:
                path.append(f"{command}{xs(x):.5f},{ys(y):.5f}")
                command = "L"
                element(group, "circle", cx=f"{xs(x):.5f}", cy=f"{ys(y):.5f}", r=3.3, **data)
        if mode == "line":
            curve = ET.Element("path", {"d": " ".join(path), "fill":"none", "stroke":color,
                                        "stroke-width":"2", "stroke-dasharray":DASHES[i] or "none"})
            group.insert(0, curve)
        y = top+18+30*i
        if mode == "line":
            sample = element(root, "line", x1=right+18, x2=right+53, y1=y-5, y2=y-5,
                             stroke=color, stroke_width=2)
            if DASHES[i]:
                sample.set("stroke-dasharray", DASHES[i])
        if categories:
            element(root, "rect", x=right+30, y=y-11, width=12, height=12, fill=color)
        else:
            element(root, "circle", cx=right+36, cy=y-5, r=3.3, fill=color)
        label(root, item["label"], right+64, y, 14, "start")
    scale = {"plot": [left, right, top, bottom], "x_domain": [xlo, xhi], "y_domain": [ylo,yhi],
             "categories": categories, "bar_width": bar_width,
             "missing_y": missing_y if show_missing else None, "zero_mark": "circle" if categories else None}
    return root, plotted, scale


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("spec", type=Path)
    parser.add_argument("svg", type=Path)
    args = parser.parse_args()
    try:
        spec = json.loads(args.spec.read_text(encoding="utf-8"))
        columns = [item["column"] for item in spec["series"]]
        rows = read_data(args.csv, spec["x_column"], columns, spec.get("row_key"), spec.get("kind") == "bar")
        root, plotted, scale = render(spec, rows)
        args.svg.parent.mkdir(parents=True, exist_ok=True)
        ET.indent(root)
        ET.ElementTree(root).write(args.svg, encoding="utf-8", xml_declaration=True)
        report = {"source": args.csv.name, "source_sha256": hashlib.sha256(args.csv.read_bytes()).hexdigest(),
                  "x_column": spec["x_column"], "row_key": spec.get("row_key") or "CSV line",
                  "axis_labels": [spec["x_label"], spec["y_label"]], "source_rows": len(rows),
                  "series": [{**item, "plotted": len(points), "omitted_missing": len(rows)-len(points)}
                             for item, points in zip(spec["series"], plotted)],
                  "kind": spec.get("kind", "line"), "scale": scale,
                  "transform": ("categorical x, linear y, zero baseline" if spec.get("kind") == "bar"
                                else "linear axes") + "; input order; no aggregation or imputation"}
        args.svg.with_suffix(".data.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n",
                                                        encoding="utf-8")
    except (OSError, ValueError, TypeError, KeyError, AttributeError, csv.Error) as exc:
        parser.exit(1, f"chart: {exc}\n")


if __name__ == "__main__":
    main()
