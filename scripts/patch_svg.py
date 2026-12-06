"""Apply guarded, source-preserving edits to a separate SVG."""
import argparse
from collections import defaultdict
import hashlib
import json
import re
from pathlib import Path
from xml.dom import Node, minidom
from xml.parsers.expat import ExpatError

TEXT = {Node.TEXT_NODE, Node.CDATA_SECTION_NODE}


def element_children(node):
    return [child for child in node.childNodes if child.nodeType == Node.ELEMENT_NODE]


def target_node(anchor, path):
    if not isinstance(path, list) or any(type(i) is not int or i < 0 for i in path):
        raise ValueError("path must be zero-based child element indices")
    for index in path:
        children = element_children(anchor)
        if index >= len(children):
            raise ValueError("path does not resolve")
        anchor = children[index]
    return anchor


def text_runs(node):
    if node.localName not in ("text", "tspan", "textPath", "title", "desc"):
        return
    for child in node.childNodes:
        if child.nodeType in TEXT:
            yield child
        elif child.nodeType == Node.ELEMENT_NODE:
            yield from text_runs(child)


def edit_plan(document, changes):
    if document.documentElement.localName != "svg" or document.doctype:
        raise ValueError("provide standalone SVG without a DOCTYPE")
    ids = defaultdict(list)
    for node in document.getElementsByTagName("*"):
        if node.hasAttribute("id"):
            ids[node.getAttribute("id")].append(node)
    marks = set()
    plan = []
    for change in changes:
        key, field, before, after = (change[k] for k in ("id", "field", "before", "after"))
        if len(ids[key]) != 1:
            raise ValueError(f"{key}: missing or ambiguous anchor")
        if not all(isinstance(value, str) for value in (before, after)) or before == after:
            raise ValueError(f"{key}: provide different text values for before and after")
        node = target_node(ids[key][0], change.get("path", []))
        if field == "text":
            matches = [run for run in text_runs(node) if run.data == before]
            if len(matches) != 1:
                raise ValueError(f"{key}: text precondition mismatch or ambiguous run; specify path")
            edit = matches[0]
        elif re.fullmatch(r"@[a-zA-Z_][\w.-]*", field) and field not in ("@id", "@xmlns"):
            edit = node.getAttributeNode(field[1:])
            if edit is None or edit.value != before:
                raise ValueError(f"{key}: attribute precondition mismatch: {field[1:]}")
        else:
            raise ValueError(f"{key}: unsupported field {field}")
        if id(edit) in marks:
            raise ValueError(f"{key}: repeated edit target")
        marks.add(id(edit))
        if edit.nodeType == Node.CDATA_SECTION_NODE and "]]>" in after:
            raise ValueError(f"{key}: CDATA replacement contains its closing delimiter")
        plan.append((edit, change))
    return plan


def apply(plan, value):
    for edit, change in plan:
        if edit.nodeType == Node.ATTRIBUTE_NODE:
            edit.value = change[value]
        else:
            edit.data = change[value]


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("patch", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        paths = [args.source, args.patch, args.output] + ([args.report] if args.report else [])
        if len({path.resolve() for path in paths}) != len(paths):
            raise ValueError("source, patch, output and report must be separate paths")
        raw = args.source.read_bytes()
        document = minidom.parseString(raw)
        changes = json.loads(args.patch.read_text(encoding="utf-8"))
        if not isinstance(changes, list) or not changes:
            raise ValueError("provide a nonempty JSON array of guarded edits")
        before = document.toxml(encoding="utf-8")
        plan = edit_plan(document, changes)
        apply(plan, "after")
        content = document.toxml(encoding="utf-8")
        # Reverse using the exact selected objects. Several different runs can
        # legitimately receive the same label, so reselecting by text is unsafe.
        apply(plan, "before")
        if document.toxml(encoding="utf-8") != before:
            raise ValueError("source preservation check failed")
        minidom.parseString(content)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(content)
        if args.report:
            report = {"source_sha256": digest(raw), "output_sha256": digest(content),
                      "normalized_source_restored_by_inverse": True,
                      "edits": changes, "edit_count": len(changes)}
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n",
                                   encoding="utf-8")
    except (ExpatError, OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        parser.exit(1, f"patch_svg: {exc}\n")


if __name__ == "__main__":
    main()
