"""Render an evidence-linked, editable SVG from explicit node and edge geometry."""
import argparse
import itertools
import json
import math
import re
import sys
import unicodedata
from pathlib import Path
from xml.etree import ElementTree as ET

STYLES = {
    "material": ("#087a74", ""),
    "return": ("#14786f", "8 5"),
    "signal": ("#6656a4", "2 5"),
    "energy": ("#996018", "10 4 2 4"),
    "waste": ("#884953", "6 4"),
    "sequence": ("#2b527b", ""),
    "assembly": ("#617180", "10 3 2 3"),
    "activation": ("#146e64", ""),
    "inhibition": ("#91434d", ""),
    "uncertain": ("#657487", "4 4"),
    "association": ("#6656a4", "2 4"),
}
UNDIRECTED = {"assembly", "association", "uncertain"}
PORTS = {"L": (-1, 0), "R": (1, 0), "T": (0, -1), "B": (0, 1)}
SHAPES = ("box", "tank", "circle", "junction", "decision")


def require(test, message):
    if not test:
        raise ValueError(message)


def element(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {key.replace("_", "-"): str(value)
                                     for key, value in attrs.items()})


def label(parent, value, x, y, size=17, anchor="middle", color="#152a3c", weight=500):
    node = element(parent, "text", x=x, y=y, font_size=size, font_weight=weight,
                   text_anchor=anchor, fill=color)
    node.text = value
    return node


def line(parent, points, kind, directed=False):
    color, dash = STYLES[kind]
    obj = element(parent, "polyline", points=" ".join(f"{x},{y}" for x, y in points),
                  fill="none", stroke=color, stroke_width=2.6, stroke_linejoin="round")
    if dash:
        obj.set("stroke-dasharray", dash)
    if directed:
        obj.set("marker-end", f"url(#arrow-{kind})")


def numeric(x):
    return type(x) in (int, float) and math.isfinite(x)


def overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def crosses_box(start, end, box):
    interval = (0.0, 1.0)
    for a, b, low, high in zip(start, end, box[:2], box[2:]):
        if a == b:
            if not low < a < high:
                return False
            continue
        t0, t1 = sorted(((low - a) / (b - a), (high - a) / (b - a)))
        interval = max(interval[0], t0), min(interval[1], t1)
    return interval[0] < interval[1] - 1e-9


def port(box, side):
    x, y, right, bottom = box
    dx, dy = PORTS[side]
    return ((x + right) / 2 + dx * (right - x) / 2,
            (y + bottom) / 2 + dy * (bottom - y) / 2)


INTERFACE_LENGTH = 22
INTERFACE_ROLES = ("inlet", "outlet", "bidirectional", "unspecified")


def along(point, vector, distance):
    return tuple(value + component * distance for value, component in zip(point, vector))


def interface_points(node, box, interface):
    side = interface["side"]
    require(side in PORTS, f"{interface['id']}: unknown interface side")
    normal = PORTS[side]
    tangent = (-normal[1], normal[0])
    offset = interface.get("offset", 0)
    require(numeric(offset), f"{interface['id']}: invalid offset")
    flat = node.get("shape", "box") in ("box", "tank")
    span = (node["h"] if normal[0] else node["w"]) / 2
    require(offset == 0 or (flat and abs(offset) <= span-12),
            f"{interface['id']}: offset outside the usable straight side")
    base = along(port(box, side), tangent, offset)
    return base, along(base, normal, INTERFACE_LENGTH), side


def interface_label(item, base, tip, side):
    if "label_at" in item:
        return item["label_at"]
    if side in ("L", "R"):
        return (base[0]+tip[0])/2, tip[1]+17
    return tip[0]+24, tip[1]+4


def interface_index(nodes, boxes, known_ids, inside, width):
    result = {}
    for node in nodes:
        for item in node.get("interfaces", []):
            key = item["id"]
            require(re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", key) and key not in known_ids
                    and key not in PORTS, f"duplicate or invalid interface ID: {key}")
            known_ids.add(key)
            require(item["role"] in INTERFACE_ROLES, f"{key}: invalid interface role")
            require(all(isinstance(item[field], str) and item[field].strip()
                        for field in ("source", "label")), f"{key}: source and label are required")
            base, tip, side = interface_points(node, boxes[node["id"]], item)
            require(inside(tip), f"{key}: interface crosses the main panel boundary")
            require(all(other[0] != node["id"] or other[4] != side or math.dist(base, other[2]) >= 13
                        for other in result.values()), f"{key}: interface symbols overlap")
            require(all(other == node["id"] or not crosses_box(base, tip, box)
                        for other, box in boxes.items()), f"{key}: interface enters another component")
            anchor = interface_label(item, base, tip, side)
            require(inside(anchor), f"{key}: move the interface label inside the main panel")
            require_fit(key, 12, 2*min(anchor[0]-12,width-12-anchor[0]), key)
            result[key] = (node["id"], item, base, tip, side)
    return result


def estimated_width(text, size):
    """Conservative estimate for the built-in font stack, in SVG units."""
    widths = {"i": 0.37, "l": 0.37, "I": 0.44, "m": 0.94, "w": 0.87,
              "M": 0.96, "W": 1.05, " ": 0.38}
    units = 0.0
    for char in text:
        if unicodedata.category(char) in ("Mn", "Me", "Cf"):
            continue
        if unicodedata.east_asian_width(char) in ("W", "F"):
            units += 1.06
        else:
            units += widths.get(char, 0.72 if char.isupper() else 0.64)
    return units * size


def require_fit(text, size, available, where):
    require(estimated_width(text, size) <= available,
            f"{where}: label too wide, wrap text or widen its available area")


def node_text_width(shape, w, h, line_height):
    if shape == "decision":
        return w * (1 - abs(line_height)/(h/2)) - 14
    if shape in ("circle", "junction"):
        return w * math.sqrt(max(0, 1 - (line_height/(h/2))**2)) - 14
    return w - 18


def validate(spec):
    width, height = spec["width"], spec["height"]
    require(numeric(width) and width >= 260 and numeric(height) and height >= 180,
            "canvas must be at least 260 × 180")
    require(isinstance(spec["title"], str) and spec["title"].strip(), "title is required")
    require_fit(spec["title"], 26, width - 72, "title")
    if spec.get("subtitle"):
        require_fit(spec["subtitle"], 14, width - 72, "subtitle")
    nodes, edges, legend = spec["nodes"], spec["edges"], spec.get("legend", [])
    require(nodes and all(isinstance(group, list) for group in (nodes, edges, legend)),
            "nodes must be a nonempty array; edges and legend must be arrays")
    bottom = height - (52 if legend else 14)
    inset = spec.get("detail")
    if inset:
        bottom = inset["y"] - 16
    top = 92 if spec.get("subtitle") else 64

    def inside(point):
        return (len(point) == 2 and all(numeric(v) for v in point)
                and 12 <= point[0] <= width - 12 and top <= point[1] <= bottom)

    ids = {"layer-title", "layer-edges", "layer-nodes", "layer-legend",
           "layer-edge-labels", "layer-interfaces", "layer-interface-labels", "layer-detail", "layer-interface-key",
           "figure-title", "figure-description",
           *(f"arrow-{kind}" for kind in STYLES)}
    for obj in nodes + edges:
        key = obj["id"]
        require(re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", key) and key not in ids,
                f"duplicate or invalid SVG id: {key}")
        ids.add(key)
        require(isinstance(obj["source"], str) and obj["source"].strip(), f"{key}: source required")

    boxes = {}
    for node in nodes:
        key = node["id"]
        x, y, w, h = (node[k] for k in ("x", "y", "w", "h"))
        require(all(numeric(v) for v in (x, y, w, h)) and w >= 20 and h >= 20
                and inside((x, y)) and inside((x + w, y + h)), f"{key}: invalid node bounds")
        require(node.get("shape", "box") in SHAPES, f"{key}: unknown shape")
        require(isinstance(node["label"], str) and (node["label"].strip()
                or node.get("shape") == "junction"), f"{key}: label is required")
        lines = node["label"].splitlines()
        require(len(lines) * 20 + 12 <= h, f"{key}: label too tall")
        shape = node.get("shape", "box")
        for index, text in enumerate(lines):
            line_height = abs((index - (len(lines) - 1) / 2) * 20) + 8
            require_fit(text, 17, node_text_width(shape, w, h, line_height), key)
        boxes[key] = (x, y, x + w, y + h)
    for (aid, a), (bid, b) in itertools.combinations(boxes.items(), 2):
        require(not overlaps(a, b), f"overlapping nodes: {aid}, {bid}")

    interfaces = interface_index(nodes, boxes, ids, inside, width)

    shapes = {node["id"]:node.get("shape", "box") for node in nodes}

    def resolve(node, interface, offset=0):
        require(node in boxes, f"unknown component: {node}")
        require(numeric(offset), f"{node}: invalid anchor offset")
        if interface in PORTS and spec.get("mode") != "apparatus":
            box = boxes[node]
            dx, dy = PORTS[interface]
            span = ((box[3]-box[1]) if dx else (box[2]-box[0]))/2
            require(offset == 0 or (shapes[node] in ("box", "tank") and abs(offset)<=span-12),
                    f"{node}: anchor offset outside the usable straight side")
            return along(port(box,interface),(-dy,dx),offset), interface, None
        require(offset == 0, f"{node}: offset belongs to explicit interface {interface}")
        require(interface in interfaces and interfaces[interface][0] == node,
                f"{node}: unknown or missing explicit interface {interface}")
        _, record, _, tip, side = interfaces[interface]
        return tip, side, record["role"]

    paths = {}
    for edge in edges:
        key, kind = edge["id"], edge["kind"]
        require(kind in STYLES, f"{key}: unknown line kind")
        ends = edge["from"], edge["to"]
        start, from_side, from_role = resolve(*ends[0], edge.get("from_offset",0))
        end, to_side, to_role = resolve(*ends[1], edge.get("to_offset",0))
        directed = edge.get("directed", kind not in UNDIRECTED)
        require(kind not in ("activation", "inhibition") or directed is True,
                f"{key}: activation or inhibition requires a known direction")
        require(kind != "association" or directed is False, f"{key}: association has no arrow")
        if directed:
            require(from_role != "inlet" and to_role != "outlet", f"{key}: reversed interface role")
        if edge.get("aligned"):
            axis = 1 if from_side in ("L","R") else 0
            require(PORTS[from_side] == tuple(-v for v in PORTS[to_side])
                    and abs(start[axis]-end[axis]) < 1e-6 and not edge.get("via"),
                    f"{key}: interfaces are not aligned for a straight connection")
        via = edge.get("via", [])
        require(all(inside(p) for p in via), f"{key}: invalid or out-of-bounds waypoint")
        path = [start, *map(tuple, via), end]
        for a, b in zip(path, path[1:]):
            require(a != b, f"{key}: zero-length segment")
            for node, box in boxes.items():
                require(not crosses_box(a, b, box), f"{key}: line enters node {node}")
        for boundary, adjacent, side in zip((path[0], path[-1]), (path[1], path[-2]), (from_side,to_side)):
            delta = sum((b - a) * k for a, b, k in zip(boundary, adjacent, PORTS[side]))
            require(delta > 0, f"{key}: route must leave or approach the outside of port {side}")
        if edge.get("label"):
            require(inside(edge["label_at"]), f"{key}: invalid label anchor")
            x_label, y_label = edge["label_at"]
            require_fit(edge["label"], 14, 2 * (min(x_label, width-x_label)-12), key)
            extent = estimated_width(edge["label"], 14) / 2
            label_box = (x_label-extent, y_label-14, x_label+extent, y_label+3)
            for node, box in boxes.items():
                require(not overlaps(label_box, box), f"{key}: edge label overlaps {node}")
        require(type(edge.get("directed", True)) is bool, f"{key}: directed must be boolean")
        paths[key] = path

    kinds = set()
    for item in legend:
        kind = item["kind"]
        require(kind in STYLES and kind not in kinds and item["label"].strip(),
                f"invalid or duplicate legend kind: {kind}")
        legend_direction = item.get("directed", kind not in UNDIRECTED)
        require(type(legend_direction) is bool and
                (kind not in ("activation", "inhibition") or legend_direction) and
                (kind != "association" or not legend_direction), f"invalid legend direction for {kind}")
        kinds.add(kind)
    if spec.get("mode") == "mechanism":
        require({edge["kind"] for edge in edges} <= kinds, "mechanism legend omits a used relation kind")
    require(not legend or width - 88 >= 130 * len(legend), "legend needs more horizontal space")
    for item in legend:
        require_fit(item["label"], 14, (width-88)/len(legend)-54, "legend")
    if inset:
        x, y, w, h = (inset[k] for k in ("x", "y", "w", "h"))
        window = inset["window"]
        require(all(numeric(v) for v in (x, y, w, h, *window))
                and len(window) == 4 and min(window[2:]) >= 12, "invalid detail window")
        view_x, view_y, view_w, view_h = window
        require(inside((view_x, view_y)) and inside((view_x+view_w, view_y+view_h)),
                "detail window outside the main panel")
        require(x >= 24 and w >= 260 and h >= 110 and x+w <= width-24
                and y+h <= height-(60 if legend else 14), "detail panel overlaps canvas or legend")
        edge = next((e for e in edges if e["id"] == inset["edge"]), None)
        require(edge is not None and all(end[1] in interfaces for end in (edge["from"],edge["to"])),
                "detail requires an edge with two explicit interfaces")
        for _, key in (edge["from"],edge["to"]):
            for px, py in interfaces[key][2:4]:
                require(view_x <= px <= view_x+view_w and view_y <= py <= view_y+view_h,
                        f"detail window does not contain interface {key}")
        require(min((w-30)/view_w, (h-61)/view_h) > 1, "detail panel must enlarge the main view")
        require_fit(inset["key"], 12, view_w-12, "detail key")
        require_fit(inset["title"], 15, w-32, "detail title")
        detail_names = [f"{key}  {interfaces[key][1]['label']}" for _, key in (edge["from"],edge["to"])]
        for name in detail_names:
            require_fit(name, 13, (w-46)/2, "detail interface label")
    key_box = spec.get("interface_key")
    if key_box:
        require(inset is not None, "reserve an inset row for the interface list")
        x, y, w, h = (key_box[k] for k in ("x","y","w","h"))
        ix, iy, iw, ih = (inset[k] for k in ("x","y","w","h"))
        require(all(numeric(value) for value in (x,y,w,h)) and x >= 24 and y >= inset["y"]
                and w >= 240 and x+w <= width-24 and y+h <= height-(60 if legend else 14)
                and not overlaps((x,y,x+w,y+h),(ix,iy,ix+iw,iy+ih)),
                "interface list overlaps main panel, inset or legend")
        require(h >= 44 + math.ceil(len(interfaces)/2)*22, "interface list needs more rows")
        for key, (_, record, _, _, _) in interfaces.items():
            require_fit(f"{key}  {record['label']}", 12, (w-36)/2, "interface list")
    return paths, interfaces


def draw_node(parent, node):
    x, y, w, h = (node[k] for k in ("x", "y", "w", "h"))
    cx, cy = x + w / 2, y + h / 2
    group = element(parent, "g", id=node["id"], data_source=node["source"])
    shape = node.get("shape", "box")
    style = {"fill": "#f2f8fb", "stroke": "#46677e", "stroke_width": 1.6}
    if shape in ("circle", "junction"):
        if shape == "junction":
            style["fill"] = "#d8efec"
        element(group, "ellipse", cx=cx, cy=cy, rx=w/2, ry=h/2, **style)
    elif shape == "decision":
        points = f"{cx},{y} {x+w},{cy} {cx},{y+h} {x},{cy}"
        element(group, "polygon", points=points, **style)
    else:
        element(group, "rect", x=x, y=y, width=w, height=h, rx=9, **style)
        if shape == "tank":
            element(group, "path", d=f"M {x+7},{y+16} Q {cx},{y+28} {x+w-7},{y+16}",
                    fill="none", stroke="#8ba5b6", stroke_width=1.3)
    lines = node["label"].splitlines()
    for i, text in enumerate(lines):
        obj = label(group, text, cx, cy + 6 + (i - (len(lines) - 1)/2) * 20)
        obj.set("id", f"{node['id']}:label:{i+1}")
        obj.set("data-fit", "parent")


def draw_interfaces(parent, labels, interfaces):
    for key, (component, record, base, tip, side) in interfaces.items():
        normal = PORTS[side]
        tangent = -normal[1], normal[0]
        outer_center = along(tip, normal, -4)
        collar = along(base, normal, -2)
        group = element(parent, "g", id=key, data_source=record["source"],
                        data_component=component, data_side=side, data_role=record["role"],
                        data_tip=f"{tip[0]},{tip[1]}")
        element(group, "title").text = record["label"]
        corners = [along(point, tangent, offset) for point, offset in
                   ((collar,-5),(outer_center,-5),(outer_center,5),(collar,5))]
        element(group,"polygon",points=" ".join(f"{x},{y}" for x,y in corners),
                fill="#e3eef5",stroke="#37576c",stroke_width=1.15)
        element(group,"circle",cx=outer_center[0],cy=outer_center[1],r=4,
                fill="#fff",stroke="#37576c",stroke_width=1.25)
        tag = label(labels,key,*interface_label(record,base,tip,side),size=12,color="#37576c",weight=700)
        tag.set("data-interface",key)


def draw_detail(root, spec, interfaces):
    detail = spec["detail"]
    x, y, w, h = (detail[key] for key in ("x","y","w","h"))
    vx, vy, vw, vh = detail["window"]
    edge = next(item for item in spec["edges"] if item["id"]==detail["edge"])
    a, b = (endpoint[1] for endpoint in (edge["from"],edge["to"]))
    group = element(root,"g",id="layer-detail",data_edge=edge["id"],data_interfaces=f"{a} {b}")
    element(group,"rect",x=vx,y=vy,width=vw,height=vh,rx=5,fill="none",
            stroke="#7791a6",stroke_width=1.2,stroke_dasharray="4 4")
    label(group,detail["key"],vx+6,vy-7,12,"start","#37576c",700)
    element(group,"rect",x=x,y=y,width=w,height=h,rx=10,fill="#f8fbfd",stroke="#bccdd9",stroke_width=1.4)
    label(group,detail["title"],x+16,y+25,15,"start",weight=700)
    zoom = element(group,"svg",x=x+15,y=y+32,width=w-30,height=h-61,
                   viewBox=f"{vx} {vy} {vw} {vh}",preserveAspectRatio="xMidYMid meet",overflow="hidden")
    for layer in ("layer-edges","layer-nodes","layer-interfaces"):
        element(zoom,"use",href="#"+layer)
    label(group,f"{a}  {interfaces[a][1]['label']}",x+16,y+h-12,13,"start")
    label(group,f"{b}  {interfaces[b][1]['label']}",x+w-16,y+h-12,13,"end")


def draw_interface_key(root, box, interfaces):
    x, y, w, h = (box[key] for key in ("x","y","w","h"))
    group = element(root,"g",id="layer-interface-key")
    element(group,"rect",x=x,y=y,width=w,height=h,rx=10,fill="#f8fbfd",stroke="#bccdd9",stroke_width=1.4)
    label(group,"接口索引",x+16,y+25,15,"start",weight=700)
    per_column = math.ceil(len(interfaces)/2)
    for index, key in enumerate(sorted(interfaces)):
        column, row = divmod(index,per_column)
        entry = label(group,f"{key}  {interfaces[key][1]['label']}",
                      x+16+column*w/2,y+52+row*22,12,"start")
        entry.set("data-interface",key)


def render(spec):
    paths, interfaces = validate(spec)
    width, height = spec["width"], spec["height"]
    root = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "width": str(width),
                             "height": str(height), "viewBox": f"0 0 {width} {height}",
                             "role": "img", "aria-labelledby": "figure-title figure-description",
                             "font-family": spec.get("font", "Noto Sans CJK SC, PingFang SC, Arial, sans-serif")})
    element(root, "title", id="figure-title").text = spec["title"]
    element(root, "desc", id="figure-description").text = spec.get("subtitle") or spec["title"]
    element(root, "rect", width=width, height=height, fill="#ffffff")
    defs = element(root, "defs")
    for kind, (color, _) in STYLES.items():
        marker = element(defs, "marker", id=f"arrow-{kind}", viewBox="0 0 10 10", refX=10, refY=5,
                         markerWidth=4, markerHeight=4, orient="auto")
        if kind == "inhibition":
            element(marker, "path", d="M 9,0 V 10", fill="none", stroke=color, stroke_width=2)
        elif kind == "uncertain":
            element(marker, "path", d="M 1,1 L 9,5 L 1,9", fill="none", stroke=color, stroke_width=1.6)
        else:
            element(marker, "path", d="M 0,0 L 10,5 L 0,10 Z", fill=color)
    heading = element(root, "g", id="layer-title")
    label(heading, spec["title"], 36, 42, 26, "start", weight=700)
    if spec.get("subtitle"):
        label(heading, spec["subtitle"], 36, 69, 14, "start", "#52697a")
    edges = element(root, "g", id="layer-edges")
    for edge in spec["edges"]:
        group = element(edges, "g", id=edge["id"], data_source=edge["source"],
                        data_from=":".join(edge["from"]), data_to=":".join(edge["to"]), data_kind=edge["kind"])
        line(group, paths[edge["id"]], edge["kind"],
             edge.get("directed", edge["kind"] not in UNDIRECTED))
    nodes = element(root, "g", id="layer-nodes")
    for node in spec["nodes"]:
        draw_node(nodes, node)
    interface_layer = element(root,"g",id="layer-interfaces")
    interface_labels = element(root,"g",id="layer-interface-labels")
    draw_interfaces(interface_layer, interface_labels, interfaces)
    if spec.get("detail"):
        draw_detail(root, spec, interfaces)
    if spec.get("interface_key"):
        draw_interface_key(root, spec["interface_key"], interfaces)
    annotations = element(root, "g", id="layer-edge-labels")
    for edge in spec["edges"]:
        if edge.get("label"):
            obj = label(annotations, edge["label"], *edge["label_at"], size=14)
            obj.set("id", f"{edge['id']}:label")
            obj.set("data-source", edge["source"])
    if spec.get("legend"):
        legend = element(root, "g", id="layer-legend")
        y = height - 25
        element(legend, "line", x1=36, y1=y-19, x2=width-36, y2=y-19, stroke="#d8e3eb")
        step = (width - 88)/len(spec["legend"])
        for index, item in enumerate(spec["legend"]):
            kind = item["kind"]
            x = 44 + index * step
            line(legend, [(x, y), (x+35, y)], kind, item.get("directed", kind not in UNDIRECTED))
            label(legend, item["label"], x+47, y+5, 14, "start")
    return root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        svg = render(json.loads(args.spec.read_text(encoding="utf-8")))
        ET.indent(svg)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        ET.ElementTree(svg).write(args.output, encoding="utf-8", xml_declaration=True)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(f"draw: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
