# 用绘图规格复查图面

把原始输入相对于输入根目录的可核对来源同时写进绘图规格。作图和检查复用对象 ID、边方向和接口角色。

- 根对象加 `case_id`。节点、接口和边仍用 [绘图接口](interface.md) 定义，`source` 放可读的来源简写。每项可附结构化 `evidence` 数组，使用 [交付审计](audit.md) 的文件、定位、摘录和版本哈希。
- 例如，节点的证据可写为 `"evidence":[{"file":"material.md","locator":{"kind":"lines","start":3},"quote":"储液瓶"}]`。图像证据确认后在对应图元加 `visual_review`，注明检查了哪个页面或图。证据未决时用 `unresolved` 保存实际原因。
- 出图并保存以后运行 `python3 scripts/audit_figure.py SPEC.json FIGURE.svg --input-root INPUT --output-root OUTPUT --report REPORT.json`。图路径相对于输出根目录。脚本根据规格检查 SVG 实际对象、文字、端口归属、方向、端口几何和关系符号，以及各项来源是否定位得到。它生成审计报告，供核对规格和产物的偏差。
- 出图前还要从订单单独列出必交文件、必须表达的关系和保留条件。该列表用于发现读材料阶段的漏项。最终人工对照完整订单和原文检查图面。手绘 SVG 或其他输出可手工复核，或使用通用[双向审计](coverage.md)。

参见 `examples/diagram.json` 中带结构化定位的水路示例。普通绘图规格仍可直接用绘图脚本。若订单没有要求附上审计报告，报告留在工作目录。
