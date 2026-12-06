"""Compare a frozen work-order checklist to artifact claims in both directions."""
import argparse
import json
import math
from pathlib import Path
import subprocess
from xml.etree import ElementTree as ET

from audit_delivery import check_locator, digest, file_under, need, normalized, pointer, read

CLAIM_STATES = {"verified", "partial", "missing", "unverified"}


def index_ids(path):
    result = {}
    root = ET.parse(path).getroot()
    need(root.tag == "{http://www.w3.org/2000/svg}svg", "figure is not an SVG")
    for element in root.iter():
        key = element.get("id")
        if key:
            need(key not in result, f"duplicate SVG ID: {key}")
            result[key] = element
    return result


def by_id(items, name):
    output = {}
    for item in items:
        key = item["id"]
        need(isinstance(key, str) and key.strip() and key not in output, f"{name}: invalid or duplicate ID {key}")
        output[key] = item
    return output


def check_connection(node, objects, directed=True):
    polyline = node.find("{http://www.w3.org/2000/svg}polyline")
    need(polyline is not None, "connection has no visible polyline")
    vertices = polyline.get("points","").split()
    need(len(vertices) >= 2, "connection needs two visible endpoints")
    for attr, actual in zip(("data-from","data-to"),(vertices[0],vertices[-1])):
        component, interface = node.attrib[attr].split(":",1)
        endpoint = objects[interface]
        need(endpoint.get("data-component")==component, f"{interface}: interface owner differs")
        coordinates = (tuple(map(float,point.split(","))) for point in (actual,endpoint.attrib["data-tip"]))
        drawn, tip = coordinates
        need(len(drawn)==len(tip)==2 and math.dist(drawn,tip) <= .001,
             f"{interface}: drawn connection misses visible interface")
    has_arrow = bool(polyline.get("marker-end"))
    need(has_arrow is directed, "connection arrow differs from reviewed direction")


def inspect(plan, mapping, input_root, output_root):
    need(plan["case_id"] == mapping["case_id"], "case_id differs between plan and mapping")
    requirements = by_id(plan["requirements"], "plan")
    claims = by_id(mapping["claims"], "mapping")
    need(bool(requirements), "checklist is empty")
    errors = []
    unresolved = []
    evidence_log = {}
    paths = {}
    svg_cache = {}
    recorded = set()

    def file(name):
        if name not in paths:
            paths[name] = file_under(output_root, name)
        return paths[name]

    def svg(name):
        if name not in svg_cache:
            svg_cache[name] = index_ids(file(name))
        return svg_cache[name]

    def targets_for(requirement, target):
        name = target["file"]
        if "one_of_files" in requirement:
            need(name in requirement["one_of_files"], f"unexpected deliverable file {name}")
        path = file(name)
        if "id" in target:
            need(path.suffix.lower() == ".svg", "object ID target requires an SVG")
            node = svg(name)[target["id"]]
            for attr, value in target.get("expect", {}).items():
                need(node.get(attr) == value, f"{name} #{target['id']}: {attr} differs from the reviewed claim")
            if "marker" in target:
                polyline = node.find("{http://www.w3.org/2000/svg}polyline")
                need(polyline is not None and polyline.get("marker-end") == target["marker"],
                     f"{name} #{target['id']}: relation marker differs from the specification")
            if target.get("connected"):
                check_connection(node,svg(name),target.get("directed",True))
            if "text" in target:
                need(normalized("".join(node.itertext())) == normalized(target["text"]),
                     f"{name} #{target['id']}: visible text differs from the reviewed claim")
            return (name,target["id"])
        if "pointer" in target:
            value = pointer(read(path), target["pointer"])
            if "equals" in target:
                need(value == target["equals"], f"{name} {target['pointer']}: expected value differs")
        return (name,None)

    for key in sorted(set(claims)-set(requirements)):
        errors.append(f"{key}: mapping ID has no checklist requirement")
    for key, requirement in requirements.items():
        try:
            need(isinstance(requirement["ask"], str) and requirement["ask"].strip(), "empty requirement description")
            claim = claims[key]
            status = claim["status"]
            need(status in CLAIM_STATES, f"invalid status {status}")
            if status != "verified":
                need(isinstance(claim.get("note"),str) and claim["note"].strip(),
                     "unresolved claim needs a specific reason")
                unresolved.append({"id":key,"status":status,"note":claim["note"]})
            origins = requirement.get("sources", [])
            outcomes = []
            for source in origins:
                path = file_under(input_root,source["file"])
                if "sha256" in source:
                    need(source["sha256"]==digest(path), "source version hash differs")
                outcome = check_locator(path,source)
                if outcome.endswith("pending review") and status=="verified":
                    need(bool(claim.get("visual_review","").strip()), "verified visual evidence requires a review note")
                outcomes.append({"file":source["file"],"locator":source["locator"],"sha256":digest(path)})
            targets = claim.get("targets", [])
            if status == "verified":
                need(origins and targets, "verified claim needs both source and actual target")
                need(isinstance(claim.get("review"),str) and claim["review"].strip(),
                     "verified claim needs a semantic or delivery review note")
            associated = [targets_for(requirement,target) for target in targets]
            if status == "verified":
                expected = [targets_for(requirement,target) for target in requirement.get("expected_targets",[])]
                need(set(expected) <= set(associated), "mapping omitted a reviewed target from the plan")
            if outcomes:
                recorded.update(associated)
            evidence_log[key]={"status":status,"sources":outcomes,"targets":[list(item) for item in associated]}
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, OSError, ET.ParseError,
                subprocess.TimeoutExpired) as exc:
            errors.append(f"{key}: {exc}")

    for scope in plan.get("svg_scopes", []):
        try:
            name = scope["file"]
            objects = svg(name)
            for key in scope["groups"]:
                group = objects[key]
                for node in group:
                    obj_id = node.get("id")
                    need(obj_id, f"{name} #{key}: scoped element lacks a stable ID")
                    if (name,obj_id) not in recorded:
                        errors.append(f"{name} #{obj_id}: drawn object has no planned requirement")
        except (ValueError, KeyError, TypeError, OSError, ET.ParseError) as exc:
            errors.append(f"reverse SVG coverage: {exc}")

    state = "failed" if errors else "incomplete" if unresolved else "passed"
    return {"case_id":plan["case_id"],"status":state,"requirements":len(requirements),
            "crosswalk":evidence_log,"unresolved":unresolved,"errors":errors,
            "scope":"mechanical traceability only; review scientific meaning and actual rendered output separately"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan",type=Path)
    p.add_argument("mapping",type=Path)
    p.add_argument("--input-root",type=Path,required=True)
    p.add_argument("--output-root",type=Path,required=True)
    p.add_argument("--report",type=Path,required=True)
    args = p.parse_args()
    try:
        report=inspect(read(args.plan),read(args.mapping),args.input_root.resolve(),args.output_root.resolve())
        args.report.parent.mkdir(parents=True,exist_ok=True)
        args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        print(f"{report['status']}: {report['requirements']} requirements, {len(report['errors'])} errors, {len(report['unresolved'])} unresolved")
        for issue in report["errors"]:
            print(issue)
        return {"passed":0,"failed":1,"incomplete":2}[report["status"]]
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        p.exit(1, f"audit_coverage: {exc}\n")


if __name__=="__main__":
    raise SystemExit(main())
