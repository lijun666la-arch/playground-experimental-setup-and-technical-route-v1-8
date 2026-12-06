---
name: source-linked-research-diagrams
description: Create or revise editable research apparatus, workflow, route, mechanism, and data figures from supplied evidence. Use for source-grounded drawing, figure editing, or SVG/PNG/PDF delivery.
---

# 科研装置与技术路线图

## 1. 逐张图读订单和原始材料

读取 `/input/case.json`、`task.md`、订单引用的原图和原数据，查看 `environment/resources.yaml`。用订单的原始契约在 `/app/output/result.json` 保存真实初始状态。列出每张图的必画、必保留和必交要求，保留原始文件名和字段。工作记录写 `/app/work`。

按 [取证规则](references/extraction.md) 核对原文、原数据及实际图页。用一份绘图规格记录对象 ID、来源位置、端点、方向和每张图的绘制约束。图面依据不清楚时，保留待确认信息。核对订单是否还有未进入规格的要求。

## 2. 按订单出图，每完成一张就交付

| 要求 | 处理 |
|---|---|
| 装置与材料流向 | [接口分支](references/apparatus.md)核对实例、接口归属和起止位置。不同流向各用有意义的符号。 |
| 步骤与技术路线 | [绘图工具](references/interface.md)表达步骤编号、先后条件、阶段产物与存续依赖。 |
| 机制关系 | [机制分支](references/mechanism.md)分别核对原图箭头、作用类型与证据。只有订单涉及机制时使用。 |
| 数据图 | 用原始数据调用 `scripts/chart.py` 或适合该图型的工具，保留单位、缺值规则与映射。 |
| 编辑源图 | 按[编辑规则](references/drawing.md#编辑已有图)先保存原件哈希，按实际范围定位修改，保留图层、其他对象和格式。 |

每完成一张就保存可编辑源、实际生成的目标导出和对应的 `result.json` 字段。一张卡住时先保全它的可用源，再做其他图。优先让每张图有可用交付件，并按[导出说明](references/delivery.md)切换可用后端。

## 3. 交付前对照原订单快检

打开实际 SVG 和导出缩览。对每张图核对三项：

1. **必画关系。** 按原订单逐条查图，尤其是支路、回流、废料去向和终止条件。机制图回看实际原图和图注。数据图回查实际数值、单位及零值与缺失值。原图编辑对照指定范围和其他对象。
2. **可见端点。** 沿实际线段从起点看到终点，确认接到正确接口或目标节点，方向和箭头、钝端等符号符合原文。需要定位具体疑点时，用[绘图规格验收](references/figure-spec.md)或手工复核。
3. **交付完整。** 核对原订单要求的源文件、PNG、PDF 或其他格式与最终文件名。打开实际导出件，确认 `result.json` 的 `case_id`、必填字段和相对路径与实际文件对应。

有明确疑点时按[交付审计](references/audit.md)检查字段、数据、导出或编辑范围。报告放工作目录。时间或工具不足时，保留已经生成的文件，按原契约注明未完成或未核验项。

## 最小示例

脚本路径相对于本目录，评测安装于 `/skills/weekly-skill`。Python 3.9+ 标准库可运行绘图和证据校验。真实导出需可用后端。

```sh
python3 scripts/draw.py examples/diagram.json /tmp/diagram-demo/demo.svg
python3 scripts/export.py /tmp/diagram-demo/demo.svg /tmp/diagram-demo/demo --dpi 192
python3 scripts/audit_figure.py examples/diagram.json demo.svg --input-root examples \
  --output-root /tmp/diagram-demo --report /tmp/diagram-demo/report.json
```

样例交付一张水路装置图，八个接口可见，放大图指向主图同一位置。另有台架机制示例 `examples/control-mechanism.json`、柱状图 `examples/bar.json` 和原图编辑 `examples/grouped-edit.json`，用于检查各分支工具。
