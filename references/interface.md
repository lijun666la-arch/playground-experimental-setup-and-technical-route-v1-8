# JSON 图元与布局

`draw.py SPEC.json FIGURE.svg` 使用固定坐标，运行前确认单位为 SVG 用户坐标。字段见 `examples/diagram.json`。

- 根对象 `title`、`width`、`height`、`nodes`、`edges`。可选 `subtitle`、`font`、`legend`。选用实际安装的字体族，默认由系统处理 CJK 回退。
- 节点 `id,label,x,y,w,h,source`。ID 唯一且用字母开头，接受数字、横线、下划线和点。标签可含换行。可选 `shape` 为 box、tank、circle、junction、decision，部件/步骤默认 box。复杂插图可编辑生成的 SVG，ID 与证据表保持同步。circle 与 junction 的椭圆端点仅在四个正交方向开放。
- 边 `id,from,to,kind,source`。装置模式使用 `[节点ID, 接口ID]`，生成接口符号和连线，详见[装置接口](apparatus.md)。流程模式可用 `[节点ID, L/R/T/B]`。方向由 from 到 to。kind 支持 material、return、signal、energy、waste、sequence、assembly、activation、inhibition、uncertain、association。可选 `via`，为中间折点数组。`label` 非空时必须同时给 `label_at` 锚点。 `directed:false` 用于无已知方向的连接，装配默认无箭头。
- 图例项目用 `{kind,label}`，列出实际用到的类型，配色及线型与边共享。特殊语义或混合有向无向边时人工检查并在图例注明区别。图例默认占据底部预留区域。
- source 是包含文件和定位的简短字符串，写入 SVG 对象的 `data-source`。如一个对象来自多份材料，在独立证据表用对象 ID 关联全部定位。
- 程序会拦截无效端口、重复 ID、越界图元、节点重叠、线路穿框及入射方向错误。生成时预估可用字宽，遇到过长文字或标签压住框会要求换行、挪位或展宽。实际字宽、交叉、字形和笔画仍需用导出预览复核。大图应先排主线，给返回通路和边标签留出空白。
