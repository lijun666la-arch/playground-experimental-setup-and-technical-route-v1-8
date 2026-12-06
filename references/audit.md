# 交付前核验

用订单明确的输出字段与类型制作工作区审计清单。不要用审计清单替代案例原始契约。先组装 `/app/output/result.json`，再对可编辑对象、源定位、导出件和标签过一遍实际文件检查。最小示例见 `examples/audit.json`。

```sh
python3 /skills/weekly-skill/scripts/audit_delivery.py /app/work/audit.json \
  --input-root /input --output-root /app/output --report /app/output/audit-report.json
```

- `case_id` 与原输入一致。清单 `fields` 的每项用 JSON Pointer `path` 和 `type` 声明必需字段，可附 `nonempty`、`enum`、`equals`。`files` 列出实际必交文件的输出相对路径。对输出契约其他事项（值域、每个数组元素、互斥规则等）逐项查原契约，适时追加具体的指针检查。契约要求固定文件集合时，审计报告放工作目录，最终文档内保留可必要的核验结论。
- 清单 `figures` 列出 `svg` 和 `evidence`。证据项含目标 SVG 对象 `id`、输入相对路径 `file`、`locator`，可填 `quote` 和已知版本的 `sha256`。定位支持行段 `{"kind":"lines","start":2,"end":4}`、PDF 页 `{"kind":"pdf_page","page":3}`、原 SVG 对象 `{"kind":"svg_id","id":"panel-1"}`、CSV 行列 `{"kind":"csv_row","key_column":"sample","key":"A","column":"temp"}`。存在多个来源时重复填同一对象 ID。对原图单独可见的 PDF 证据加 `visual_only:true`，打开实际页面核查图注和对象并记录人工结果。PDF 位置检查使用 `pdftotext` 或 `pypdf`。源文件在其他允许目录时，以可复核的共同来源根运行。
- `chart_map` 与 `csv` 分别链接生成的数据映射 JSON 与原始 CSV。审计逐系列验证源文件哈希、CSV 行键、数值、缺失计数和图元位置。手工或其他工具生成的图由 Agent 按同一原则对照源数据验收。
- 使用本 Skill 的 SVG 补丁工具时，设置 `edit_source` 与 `edit_log`。从原件独立复放允许的修改，并与最终 SVG 做字节比较，核对其他对象、样式与图层保留。
- 同图导出可设 `png`、`pdf`、`export_log` 和目标 `dpi`。原生导出脚本写入三份文件的哈希。审计检查 PNG 块校验、响应像素与物理 DPI、PDF 页数及画布尺寸。PDF 尺寸核验需 `pdfinfo` 或 `pypdf`。浏览器导出可报告真实文字边界超出画布或节点的对象。字体嵌入、肉眼可读性、科学意义和导出外观仍要检查。生成报告后只声明实际通过的检测项。
- 图按案例分组记录实际输入范围、图元数量、数据行数、完成文件数、执行工具、失败/修改次数与耗时。对公平对照使用相同输入、模型和预算，预先定义完整率、关系错误数、返工或耗时的计量方式，保留原始结果。平台正式对照与评分由平台生成。
