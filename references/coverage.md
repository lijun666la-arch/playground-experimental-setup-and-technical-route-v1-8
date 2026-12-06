# 双向验收规格

```sh
python3 "$SKILL_DIR/scripts/audit_coverage.py" /app/work/requirements-plan.json /app/work/coverage.json \
    --input-root /input --output-root /app/output --report /app/work/coverage-report.json
```

- 计划含 `case_id` 和 `requirements`。每项填写 `id`、`ask`、`sources`。来源沿用交付审计的 `file, locator, quote, sha256`。订单类要求指向订单文件相应位置；图面事实指向科学材料。支持在已知文件名时加 `one_of_files`。尽量给核心对象加 `expected_targets`，固定根据原文核实的对象属性、文本或 JSON 值。
- 交付清单含同一个 `case_id` 和 `claims`。每项用原 `id`、`status`、`targets` 绑定真实结果。状态可为 `verified`、`partial`、`missing` 或 `unverified`。完全核实的要有 `review`，写出人工核实的实际依据和范围。视觉 PDF 证据附 `visual_review`。未完成项填写具体 `note`。
- 目标可为 `{"file":"figure.svg","id":"E17","expect":{"data-from":"mixer:X2","data-to":"collector:Y1"},"connected":true}`。 `connected` 校验折线实际起点终点、归属、接口锚和箭头。无向连接可加 `directed:false`。还支持 `{"file":"figure.svg","id":"stage2","text":"已核实的可见文字"}` 和 `{"file":"result.json","pointer":"/case_id","equals":"case-A"}`。路径及 SVG ID 用实际交付的值。
- 计划可指定 `"svg_scopes":[{"file":"figure.svg","groups":["layer-nodes","layer-edges","layer-interfaces"]}]`。每个组的直接子对象须有稳定 ID，且绑定到计划中有来源的要求。其他工具生成的 SVG 可指定其实际图层；图例修饰和排版饰件放在范围外，关键科学对象放在范围内。
- 技术通过为退出码 0。缺计划项、绑定错误、错误断言和无证据对象为 1。明确记录的部分结果或待确认项为 2。后两种状态需要修正或按原任务契约诚实标注。这些文件用于工作区核验；不要擅自改变最终交付契约。
