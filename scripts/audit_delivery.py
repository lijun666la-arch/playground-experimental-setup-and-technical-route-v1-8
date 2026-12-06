"""Check case fields, source locators, editable objects and actual exports."""
import argparse
import csv
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import shutil
import struct
import subprocess
import unicodedata
from xml.dom import minidom
from xml.parsers.expat import ExpatError
from xml.etree import ElementTree as ET
import zlib

from export import dimensions
from patch_svg import apply, edit_plan

SVG = "{http://www.w3.org/2000/svg}"
TYPES = {"string": str, "object": dict, "array": list, "integer": int,
         "number": (int, float), "boolean": bool, "null": type(None)}
MISSING = {"", "na", "n/a", "nan"}


def need(test, message):
    if not test:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def file_under(root, name):
    relative = Path(name)
    need(not relative.is_absolute() and ".." not in relative.parts, f"expected relative path: {name}")
    path = (root / relative).resolve()
    need(path.is_relative_to(root) and path.is_file(), f"missing or out-of-root file: {name}")
    return path


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def command(name, *args):
    need(shutil.which(name), f"{name} unavailable")
    call = subprocess.run([name, *map(str, args)], capture_output=True, timeout=20)
    need(call.returncode == 0, f"{name} failed: {call.stderr.decode(errors='replace')[:400]}")
    return call.stdout.decode(errors="replace")


def pointer(obj, path):
    need(path.startswith("/"), f"expected JSON pointer: {path}")
    for key in path[1:].split("/"):
        key = key.replace("~1", "/").replace("~0", "~")
        if isinstance(obj, list) and key.isdecimal():
            obj = obj[int(key)]
        else:
            obj = obj[key]
    return obj


def field_check(result, rule):
    path, type_name = rule["path"], rule["type"]
    value = pointer(result, path)
    valid = type(value) in (int, float) and math.isfinite(value) if type_name == "number" else type(value) is TYPES[type_name]
    need(valid, f"{path}: expected {type_name}")
    if "enum" in rule:
        need(value in rule["enum"], f"{path}: value outside allowed enum")
    if "equals" in rule:
        need(value == rule["equals"], f"{path}: expected value not found")
    if rule.get("nonempty"):
        need(bool(value.strip() if isinstance(value, str) else value), f"{path}: empty value")


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC", text).split())


def positive_int(value):
    need(type(value) is int and value > 0, "locator needs a positive integer")
    return value


def check_locator(path, item):
    locator = item["locator"]
    kind = locator["kind"]
    quote = item.get("quote", "")
    if kind == "lines":
        start = positive_int(locator["start"])
        stop = positive_int(locator.get("end", start))
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        need(start <= stop <= len(lines), "line locator outside file")
        located = "\n".join(lines[start-1:stop])
    elif kind == "pdf_page":
        need(path.suffix.lower() == ".pdf", "page locator requires a PDF")
        page = positive_int(locator["page"])
        if shutil.which("pdftotext"):
            located = command("pdftotext", "-f", page, "-l", page, "-layout", path, "-")
        else:
            try:
                from pypdf import PdfReader
            except ImportError:
                raise ValueError("need pdftotext or pypdf for PDF page location") from None
            reader = PdfReader(path)
            need(page <= len(reader.pages), "PDF page locator outside file")
            located = reader.pages[page-1].extract_text() or ""
        if locator.get("visual_only"):
            need(not quote, "visual-only PDF locations require a separate visual review, not a text quote")
            return "page exists; visual evidence pending review"
    elif kind == "svg_id":
        original = ET.parse(path).getroot()
        matches = [node for node in original.iter() if node.get("id") == locator["id"]]
        need(len(matches) == 1, "source SVG ID must resolve exactly once")
        located = "".join(matches[0].itertext())
    elif kind == "csv_row":
        with path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            fields = locator["key_column"], locator["column"]
            need(set(fields) <= set(reader.fieldnames or []), "CSV locator columns missing")
            matches = [row[fields[1]] for row in reader if row[fields[0]] == locator["key"]]
        need(len(matches) == 1 and matches[0] is not None, "CSV locator key must resolve exactly once")
        located = matches[0]
    else:
        raise ValueError(f"unsupported source locator: {kind}")
    if quote:
        need(normalized(quote) in normalized(located), "source excerpt does not match the specified location")
    return "locator resolved and excerpt matched" if quote else "locator resolved"


def inspect_png(path):
    raw = path.read_bytes()
    need(raw[:8] == b"\x89PNG\r\n\x1a\n" and raw[12:16] == b"IHDR", "invalid PNG signature")
    offset = 8
    dpi = None
    seen = set()
    while offset + 12 <= len(raw):
        length, kind = struct.unpack(">I4s", raw[offset:offset+8])
        end = offset + length + 12
        need(end <= len(raw), "truncated PNG chunk")
        body = raw[offset+4:end-4]
        need(zlib.crc32(body) == int.from_bytes(raw[end-4:end], "big"), "PNG chunk CRC mismatch")
        if kind == b"pHYs":
            x, y, unit = struct.unpack(">IIB", body[4:])
            dpi = [x*.0254, y*.0254] if unit == 1 else None
        seen.add(kind)
        offset = end
        if kind == b"IEND":
            break
    need(offset == len(raw) and {b"IHDR", b"IDAT", b"IEND"} <= seen, "PNG data or end chunk missing")
    return list(struct.unpack(">II", raw[16:24])), dpi


def inspect_pdf(path):
    need(path.read_bytes().startswith(b"%PDF-"), "invalid PDF signature")
    if shutil.which("pdfinfo"):
        result = command("pdfinfo", path)
        count = int(re.search(r"^Pages:\s+(\d+)", result, re.M)[1])
        size = [float(v) for v in re.search(r"^Page size:\s+([\d.]+) x ([\d.]+) pts", result, re.M).groups()]
        return count, size
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ValueError("need pdfinfo or pypdf for PDF inspection") from None
    reader = PdfReader(path)
    page = reader.pages[0]
    return len(reader.pages), [float(page.mediabox.width), float(page.mediabox.height)]


def export_check(output, svg, entry):
    png = file_under(output, entry["png"])
    pdf = file_under(output, entry["pdf"])
    proof = read(file_under(output, entry["export_log"]))
    need(proof["source_sha256"] == digest(svg), "export log source digest differs")
    need(proof["png_sha256"] == digest(png) and proof["pdf_sha256"] == digest(pdf),
         "PNG/PDF digest differs from export log")
    dpi = proof["png_dpi"]
    need(dpi == entry.get("dpi", dpi) and type(dpi) is int and dpi > 0, "PNG DPI differs from target")
    pixels, metadata = inspect_png(png)
    w, h = dimensions(minidom.parseString(svg.read_bytes()))
    need(all(abs(value-round(size*dpi/96)) <= 1 for value, size in zip(pixels, (w, h))), "PNG size differs from SVG")
    need(metadata and all(abs(item-dpi) < .05 for item in metadata), "PNG physical resolution differs")
    pages, size = inspect_pdf(pdf)
    need(pages == 1 and all(abs(actual-expected*.75) < 1 for actual, expected in zip(size, (w, h))),
         "PDF page count or size differs from SVG")
    return {"dpi": dpi, "png_px": pixels, "pdf_pt": size, "source_sha256": proof["source_sha256"],
            "visual_review": "required separately"}


def check_edit(output, input_root, svg, entry):
    log = read(file_under(output, entry["edit_log"]))
    source = file_under(input_root, entry["edit_source"])
    need(log["source_sha256"] == digest(source), "edit source digest differs")
    need(log["output_sha256"] == digest(svg), "edited SVG digest differs")
    need(log["normalized_source_restored_by_inverse"] is True and log["edit_count"] == len(log["edits"])
         and bool(log["edits"]), "edit log has invalid invariants")
    document = minidom.parseString(source.read_bytes())
    apply(edit_plan(document, log["edits"]), "after")
    need(document.toxml(encoding="utf-8") == svg.read_bytes(), "SVG differs outside the declared edit")
    return {"edits": log["edit_count"], "source_sha256": log["source_sha256"]}


def mark_geometry(mapping, index, obj, raw_x, raw_y):
    scale = mapping["scale"]
    left, right, top, bottom = scale["plot"]
    x0, x1 = scale["x_domain"]
    y0, y1 = scale["y_domain"]
    y = float(raw_y)
    y_at = lambda value: bottom - (bottom-top)*(value-y0)/(y1-y0)
    y_pos = y_at(y)
    if mapping["kind"] == "bar":
        category = scale["categories"].index(raw_x) + .5
        bar = scale["bar_width"]
        center = left + (right-left)*(category-x0)/(x1-x0) + (index-(len(mapping["series"])-1)/2)*bar
        baseline = y_at(0)
        x = center - .44*bar
        if y == 0 and scale.get("zero_mark") == "circle":
            tag = "circle"
            geometry = {"cx": center, "cy": baseline, "r": 4.25}
        elif y == 0:
            tag = "line"
            geometry = {"x1": x, "x2": x+.88*bar, "y1": baseline, "y2": baseline}
        else:
            tag = "rect"
            geometry = {"x": x, "y": min(y_pos, baseline), "width": .88*bar, "height": abs(y_pos-baseline)}
    else:
        tag = "circle"
        geometry = {"cx": left+(right-left)*(float(raw_x)-x0)/(x1-x0), "cy": y_pos}
    need(obj.tag == SVG+tag and all(abs(float(obj.get(key))-value) <= .001 for key,value in geometry.items()),
         f"chart mark position differs at row {obj.get('data-row')}")


def check_chart(root, mapping, path):
    need(mapping["source_sha256"] == digest(path), "chart CSV digest differs")
    x_column = mapping["x_column"]
    row_key = mapping["row_key"]
    categorical = mapping.get("kind") == "bar"
    group_nodes = [obj for obj in root.findall(f".//{SVG}g") if obj.get("data-column")]
    groups = {obj.get("data-column"): obj for obj in group_nodes}
    need(len(groups) == len(group_nodes), "duplicate chart series in SVG")
    with path.open(encoding="utf-8-sig", newline="") as f:
        table = csv.DictReader(f)
        rows = [(table.line_num, row) for row in table]
    need(len(rows) == mapping["source_rows"], "chart CSV row count differs")
    totals = {}
    for index, series in enumerate(mapping["series"]):
        column = series["column"]
        group = groups[column]
        points = [obj for obj in group if obj.get("data-row") is not None]
        expected = {}
        expected_missing = {}
        for line, row in rows:
            raw_x, raw_y = row[x_column].strip(), row[column].strip()
            valid_x = bool(raw_x) if categorical else raw_x.lower() not in MISSING
            if valid_x and raw_y.lower() not in MISSING:
                key = row[row_key] if row_key != "CSV line" else str(line)
                need(key not in expected, "chart row key repeated")
                expected[key] = (raw_x, raw_y, line)
            elif categorical and valid_x:
                key = row[row_key] if row_key != "CSV line" else str(line)
                expected_missing[key] = (raw_x, line)
        scale = mapping["scale"]
        if categorical and "missing_y" in scale:
            shown = [obj for obj in group if obj.get("data-missing-row") is not None]
            need(len(shown) == len(expected_missing), "chart missing indicator count differs from CSV")
            left, right, _, _ = scale["plot"]
            for indicator in shown:
                raw_x, number = expected_missing.pop(indicator.attrib["data-missing-row"])
                slot = (scale["categories"].index(raw_x)+.5)/len(scale["categories"])
                center = left+(right-left)*slot+(index-(len(mapping["series"])-1)/2)*scale["bar_width"]
                need(indicator.tag == SVG+"text" and indicator.text == "×"
                     and indicator.get("data-x")==raw_x and int(indicator.get("data-csv-line"))==number
                     and abs(float(indicator.get("x"))-center)<=.001
                     and abs(float(indicator.get("y"))-scale["missing_y"])<=.001,
                     "chart missing indicator differs from CSV or its designated band")
        need(len(points) == len(expected) == series["plotted"]
             and len(rows)-len(expected) == series["omitted_missing"], "chart completeness differs from the CSV")
        for point in points:
            x, y, line = expected.pop(point.get("data-row"))
            matches_x = point.get("data-x") == x if categorical else float(point.get("data-x")) == float(x)
            need(matches_x and float(point.get("data-y")) == float(y)
                 and int(point.get("data-csv-line")) == line, "chart point value differs from the CSV")
            mark_geometry(mapping, index, point, x, y)
        totals[column] = len(points)
    need(set(groups) == set(totals) and bool(totals), "chart SVG and mapping series differ")
    return totals


def audit(manifest, input_root, output_root):
    checks = []
    errors = []

    def check(where, fn):
        try:
            checks.append({"check": where, "result": fn()})
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, OSError,
                ET.ParseError, ExpatError, csv.Error, ArithmeticError, struct.error, subprocess.TimeoutExpired) as exc:
            errors.append({"check": where, "error": str(exc) or type(exc).__name__})

    def check_result():
        result = read(file_under(output_root, manifest.get("result", "result.json")))
        need(result["case_id"] == manifest["case_id"], "case_id mismatch")
        for rule in manifest["fields"]:
            check(rule["path"], lambda rule=rule: field_check(result, rule) or "field verified")
        return "case identity verified"

    check("result contract", check_result)
    for name in manifest.get("files", []):
        check(name, lambda name=name: digest(file_under(output_root, name)))
    for entry in manifest.get("figures", []):
        def check_figure():
            path = file_under(output_root, entry["svg"])
            root = ET.parse(path).getroot()
            need(root.tag == SVG+"svg", "file is not SVG")
            ids = {}
            objects_with_source = set()
            for obj in root.iter():
                key = obj.get("id")
                if key:
                    need(key not in ids, f"duplicate SVG object ID: {key}")
                    ids[key] = obj
                if key and obj.get("data-source") and obj.tag != SVG+"text":
                    objects_with_source.add(key)
            evidence = entry.get("evidence", [])
            covered = set()
            for item in evidence:
                key = item["id"]
                def verify_source():
                    need(key in ids, f"SVG object ID missing: {key}")
                    file = file_under(input_root, item["file"])
                    if item.get("sha256"):
                        need(digest(file) == item["sha256"], "source digest differs")
                    outcome = check_locator(file, item)
                    covered.add(key)
                    return {"file": item["file"], "sha256": digest(file), "locator": item["locator"], "verification": outcome}
                check(f"{entry['svg']}:{key}", verify_source)
            need(objects_with_source <= covered, f"unverified SVG objects: {sorted(objects_with_source-covered)}")
            if "chart_map" in entry:
                mapping = read(file_under(output_root, entry["chart_map"]))
                check("chart mapped values", lambda: check_chart(root, mapping, file_under(input_root, entry["csv"])))
            if "edit_log" in entry:
                check("source-preserving edit", lambda: check_edit(output_root, input_root, path, entry))
            if "export_log" in entry:
                check("export correspondence", lambda: export_check(output_root, path, entry))
            return {"svg_sha256": digest(path), "verified_objects": sorted(covered)}
        check(entry["svg"], check_figure)
    return {"status": "failed" if errors else "passed", "checks": checks, "errors": errors,
            "scope": "mechanical checks only; inspect source meaning and rendered figures separately"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--input-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = audit(read(args.manifest), args.input_root.resolve(), args.output_root.resolve())
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        print(f"{report['status']}: {len(report['checks'])} checks passed, {len(report['errors'])} errors")
        for error in report["errors"]:
            print(f"{error['check']}: {error['error']}")
        return int(bool(report["errors"]))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        parser.exit(1, f"audit_delivery: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
