"""Export a standalone editable SVG to same-canvas PDF and PNG previews."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
from xml.dom import minidom
from xml.parsers.expat import ExpatError
import zlib


def run(*command):
    call = subprocess.run(command, capture_output=True, text=True, timeout=60)
    if call.returncode:
        raise ValueError(f"{command[0]} exited {call.returncode}: {call.stderr.strip()[:1500]}")
    return call.stdout.strip()


def dimensions(svg):
    root = svg.documentElement
    if root.localName != "svg" or root.namespaceURI != "http://www.w3.org/2000/svg" or svg.doctype:
        raise ValueError("provide a standalone SVG without a DOCTYPE")
    units = {"": 1, "px": 1, "in": 96, "cm": 96/2.54, "mm": 96/25.4, "pt": 96/72, "pc": 16}
    size = []
    for name in ("width", "height"):
        match = re.fullmatch(r"\s*(\d+(?:\.\d+)?|\.\d+)\s*([a-z]*)\s*", root.getAttribute(name))
        size.append(float(match[1]) * units[match[2]] if match and match[2] in units else None)
    if None in size:
        viewbox = list(map(float, re.split(r"[ ,\s]+", root.getAttribute("viewBox").strip())))
        if len(viewbox) != 4 or any(not math.isfinite(n) for n in viewbox) or min(viewbox[2:]) <= 0:
            raise ValueError("explicit dimensions or a valid viewBox are required")
        ratio = viewbox[2] / viewbox[3]
        if size == [None, None]:
            size = viewbox[2:]
        elif size[0] is None:
            size[0] = size[1] * ratio
        else:
            size[1] = size[0] / ratio
    if not all(math.isfinite(value) and value > 0 for value in size):
        raise ValueError("nonfinite or zero canvas")
    return size


def png_resolution(path, dpi, target):
    raw = path.read_bytes()
    if raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[12:16] != b"IHDR":
        raise ValueError("export is not PNG")
    width, height = struct.unpack(">II", raw[16:24])
    if any(abs(got - want) > 1 for got, want in zip((width, height), target)):
        raise ValueError(f"PNG dimensions {width} × {height} differ from target {target}")
    ppm = round(dpi / 0.0254)
    body = b"pHYs" + struct.pack(">IIB", ppm, ppm, 1)
    phys = struct.pack(">I", 9) + body + struct.pack(">I", zlib.crc32(body))
    chunks = [raw[:8]]
    offset = 8
    while offset < len(raw):
        length, kind = struct.unpack(">I4s", raw[offset:offset+8])
        end = offset + length + 12
        if end > len(raw):
            raise ValueError("truncated PNG")
        if kind != b"pHYs":
            chunks.append(raw[offset:end])
        if kind == b"IHDR":
            chunks.append(phys)
        offset = end
    path.write_bytes(b"".join(chunks))
    return [width, height]


def export(source, prefix, dpi, backend):
    content = source.read_bytes()
    width, height = dimensions(minidom.parseString(content))
    target = [round(width * dpi / 96), round(height * dpi / 96)]
    if min(target) < 1 or max(target) > 16000 or math.prod(target) > 40000000:
        raise ValueError(f"unsupported raster size: {target}")
    available = {"inkscape": shutil.which("inkscape"), "rsvg": shutil.which("rsvg-convert"),
                 "browser": shutil.which("node")}
    backends = list(available) if backend == "auto" else [backend]
    prefix.parent.mkdir(parents=True, exist_ok=True)
    failures = []
    with tempfile.TemporaryDirectory(prefix=".export-", dir=prefix.parent) as tmp:
        png, pdf = (Path(tmp) / f"figure.{suffix}" for suffix in ("png", "pdf"))
        for candidate in backends:
            tool = available[candidate]
            if not tool:
                failures.append(f"{candidate}: executable unavailable")
                continue
            png.unlink(missing_ok=True)
            pdf.unlink(missing_ok=True)
            try:
                labels_checked = None
                if candidate == "inkscape":
                    version = run(tool, "--version")
                    run(tool, str(source), "--export-area-page", f"--export-dpi={dpi}",
                        f"--export-filename={png}")
                    run(tool, str(source), "--export-area-page", f"--export-filename={pdf}")
                elif candidate == "rsvg":
                    version = run(tool, "--version")
                    run(tool, "-w", str(target[0]), "-h", str(target[1]), "-o", str(png), str(source))
                    run(tool, "-f", "pdf", "-o", str(pdf), str(source))
                else:
                    script = Path(__file__).with_name("render_browser.cjs")
                    measured = json.loads(run(tool, str(script), str(source), str(png), str(pdf),
                                              str(width), str(height), str(dpi / 96)))
                    version, labels_checked = measured["version"], measured["labels_checked"]
                pixels = png_resolution(png, dpi, target)
                if not pdf.read_bytes().startswith(b"%PDF-"):
                    raise ValueError("export is not PDF")
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                failures.append(f"{candidate}: {exc}")
                continue
            artifact_hashes = {path.suffix[1:] + "_sha256": hashlib.sha256(path.read_bytes()).hexdigest()
                               for path in (png, pdf)}
            for artifact in (png, pdf):
                artifact.replace(prefix.with_name(prefix.name + artifact.suffix))
            report = {"status": "exported", "source": source.name,
                      "source_sha256": hashlib.sha256(content).hexdigest(),
                      "backend": candidate, "version": version, "png_pixels": pixels,
                      "browser_labels_checked": labels_checked,
                      "png_dpi": dpi, "source_canvas_css_px": [width, height], **artifact_hashes,
                      "checks": ["PNG signature, raster dimensions and dpi metadata", "PDF signature"],
                      "pending": ["visual inspection", "PDF page size and fonts"], "fallbacks": failures}
            prefix.with_name(prefix.name + ".export.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return
    raise ValueError(" | ".join(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("svg", type=Path)
    parser.add_argument("prefix", type=Path, help="output path without extension")
    parser.add_argument("--dpi", type=int, default=192)
    parser.add_argument("--backend", choices=("auto", "inkscape", "rsvg", "browser"), default="auto")
    args = parser.parse_args()
    try:
        if not 36 <= args.dpi <= 1200:
            raise ValueError("dpi must be between 36 and 1200")
        export(args.svg.resolve(), args.prefix.resolve(), args.dpi, args.backend)
    except (ExpatError, OSError, ValueError) as exc:
        parser.exit(1, f"export: {exc}\n")


if __name__ == "__main__":
    main()
