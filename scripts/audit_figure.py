"""Audit a rendered diagram using the source evidence in its drawing specification."""
import argparse
import json
from pathlib import Path

from audit_coverage import inspect
from audit_delivery import need, read
from draw import UNDIRECTED


def make_audit(spec, figure):
    """Reuse the IDs, evidence and expected relations already present in the spec."""
    records = []

    def add(item, expected, **options):
        object_id = item["id"]
        target = {"file": figure, "id": object_id, "expect": expected, **options}
        records.append((item, target))

    for node in spec["nodes"]:
        add(node, {"data-source": node["source"]}, text=node["label"])
        for interface in node.get("interfaces", []):
            add(interface,
                {"data-component": node["id"], "data-side": interface["side"], "data-role": interface["role"]},
                text=interface["label"])

    for edge in spec["edges"]:
        kind = edge["kind"]
        directed = edge.get("directed", kind not in UNDIRECTED)
        add(edge, {"data-from": ":".join(edge["from"]),
                                "data-to": ":".join(edge["to"]), "data-kind": kind},
            connected=spec.get("mode") == "apparatus", directed=directed,
            marker=f"url(#arrow-{kind})" if directed else None)

    plan = {"case_id": spec["case_id"], "requirements": [],
            "svg_scopes": [{"file": figure, "groups": ["layer-nodes", "layer-interfaces", "layer-edges"]}]}
    mapping = {"case_id": spec["case_id"], "claims": []}
    for item, target in records:
        object_id = item["id"]
        evidence = item.get("evidence", [])
        need(isinstance(evidence, list), f"{object_id}: evidence must be an array")
        plan["requirements"].append({"id":object_id, "ask":item.get("label") or object_id,
                                     "sources":evidence, "expected_targets":[target]})
        claim = {"id":object_id, "targets":[target]}
        if evidence and not item.get("unresolved"):
            claim.update(status="verified", review="machine checked against the drawing specification; review scientific meaning separately")
            if item.get("visual_review"):
                claim["visual_review"] = item["visual_review"]
        else:
            claim.update(status="unverified", note=item.get("unresolved") or "no structured source locator supplied")
        mapping["claims"].append(claim)
    return plan, mapping


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("figure", help="SVG path relative to the output root")
    parser.add_argument("--input-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        plan, mapping = make_audit(read(args.spec),args.figure)
        report = inspect(plan,mapping,args.input_root.resolve(),args.output_root.resolve())
        args.report.parent.mkdir(parents=True,exist_ok=True)
        args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        print(f"{report['status']}: {report['requirements']} objects, {len(report['errors'])} errors, {len(report['unresolved'])} unresolved")
        return {"passed":0,"failed":1,"incomplete":2}[report["status"]]
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        parser.exit(1,f"audit_figure: {exc}\n")


if __name__=="__main__":
    raise SystemExit(main())
