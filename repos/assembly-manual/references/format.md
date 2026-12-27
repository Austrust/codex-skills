# 编写与自检

在临时目录创建项目输入文件。最小完整例子见 `../examples/stand.json`。命令行示例中的 S 为技能实际路径。输出路径须尚不存在。

```bash
S="$HOME/.agents/skills/assembly-manual"
python3 "$S/scripts/build.py" --check "$S/examples/stand.json"
python3 "$S/scripts/build.py" "$S/examples/stand.json" /tmp/stand-example.html
python3 "$S/scripts/build.py" --check ./manual.json
python3 "$S/scripts/build.py" ./manual.json ./manual.html
```

## 输入

复杂装配先读 `studio.md`，用 `../examples/rack.json` 试做。下列 `scene` 用于简单零件，`view` 用于详细三维图。两种模式都支持按用途分组的 `parts.*.group`、本地实物图和核对记录。

- 顶层 `title`、`version` 定义标题和进度命名空间。改变步骤或顺序时更新版次。`parts` 以原清单编号为键，每项有 `name`（含关键规格）、`total`（单台清单总量）、`unit`（单位）、`use`（一句用途），选填 `photo`（相对 JSON 的本地 JPEG、PNG、WebP 或自绘 SVG）。避免重复内联大照片，建议先压到合适分辨率。只嵌入可公开给操作者的图，不嵌入凭据、外链脚本或未审查的 SVG。
- `overview` 是成品总览。填写 `scope`（适用机型和装配范围）、`orientation`（观察面与基准）、`start`（开工条件）、`tools`（工具与防护）、`finish`（完成状态）。提供整机 `scene`、已核实的 `figure` 或装好状态的 `view`。使用详细视图时总览省略位移或设 `pose:1`。目录由步骤标题生成。
- `steps` 是有序列表。每步填写 `type`（机械安装 `fit`、准备 `prepare`、接线 `wire`、检验 `check`）、`title`（动作和对象）、`why`（一句用途）、`before`（起点）、`tools`、`warning`、`actions`（2–4 个动作字符串）、`pass`（通过条件）、`recover`（未通过如何处理）、`caption`（方向与防错）。`phase` 可选。`parts` 按料号列出本步用料和去向。清单外的已有组件可写在 `other`，文字备注不参与计量。
- `scene` 是局部装配图。`shape` 可用 `box`（默认）、竖圆柱 `cylinder`、圆环 `ring`、六棱柱 `hex`。`at` 表示就位中心 [右,上,前]，`size` 为 [宽,高,深]。圆形与六角件的横向尺寸填外接圆直径。`ring` 必填孔径 `bore`，`hex` 选填，孔径小于内切直径。`offset` 为就位到拆开状态的位移，默认不动。同一零件的各段一起移动。`color` 用 #rrggbb，`label` 建议不超过 5 汉字，最多标注 6 处。检查面深度排序造成的遮挡，螺纹、线缆和复杂运动需要专用图形。
- `fit` 保留固定参照并给活动件非零位移。无专用 `figure` 时纸版并列显示对位和就位。若只能提供照片或剖面，用 `figure` 并填 `figureReason` 说明可见特征和局限，此文字会显示在图注。用单张组合图同时交代装前和装后。
- `overview` 和各步可用 `elevation` 选择初始视角，单位为度，范围 −85 至 85，默认 31。从下方看插座可用 −26。切换视角时在图注指出观察面，并核对纸版对位箭头、遮挡和标号。
- `figure` 可指定权威局部图或自绘剖面（路径同 photo），有 scene 时取代静态打印图，无 scene 时全程展示该图。装配几何资料不足时用已核实的平面图或照片，针序、流程、换接、验收等用最易核对的平面图或表。图注含方向和容易装错的细节。交互状态的关键信息同步写进图注或操作正文。

## 按料号核对用量

`total` 和每笔 `qty` 均为有限正数。按件、枚、个、台、颗、pc 或 pcs 计数时用整数，按长度或质量计量可用小数。`unit` 与清单逐字一致，先统一单位再填入，不自动换算。每个料号的新增量、条件件、备件、替代件及排除项之和必须等于 `total`。只计入本台清单实际列出的数量，采购包装另记。生成器会拒绝未知料号、重复 JSON 键、超量和去向不明的余量。

| 步骤用料 `kind` | 怎样填写 |
| --- | --- |
| `new`（默认） | 本步新装入或消耗的数量。 |
| `reuse` | 沿用前序步骤已经装入的 `new` 件，不再扣量。每步沿用的同料号合计不能超过前序新增总数。示例的底座第一步新增 1 件，第二步沿用 1 件，全机只需 1 件。 |
| `conditional` | 在 `reason` 写明何时才安装。 |
| `spare` | 在 `reason` 写明留作何用。 |
| `alternative` | 在 `reason` 写明可替代哪个料号及选择条件。 |
| `excluded` | 在 `reason` 说明列入原清单但本版不装的原因。 |

后四类只核对各自料号的去向，不增加可沿用量。工具不判断条件是否成立，也不自动抵扣被替代件。已选定分支时，把实际装入件列为 `new`，未选用件写明去向。把说明放在核对或选料步骤，不虚构安装动作。

同一步同料号有多种去向就用数组。例如清单中有 `"S":{"name":"螺钉","total":5,"unit":"枚","use":"紧固底板"}`，对应步骤的用料可写成

```json
{
  "parts": {
    "S": [
      {"qty": 4, "unit": "枚", "kind": "new"},
      {"qty": 1, "unit": "枚", "kind": "spare", "reason": "留作滑牙时更换"}
    ]
  }
}
```

旧清单的 `"total":"1 件"`、步骤的 `"A":"1件"` 仍可读取。旧步骤只写数字时采用该料号的清单单位，默认按新增计算。范围、约数、包装说明和混合单位要先核实再拆分。旧 `other` 的沿用备注仍可显示，需校验数量时改用 `reuse`。

## 重复位置与交接记录

每步可加一张 `record`。每个位置单独一行，行名全册唯一，同名位置重复测量时注明冷态、热态等阶段。核对表优先拆成可读的小组，工序和纸版图仍须同页。实测单位写在列名。真实针号未测时留空，逻辑针号只作索引。

```json
{"record":{"title":"按两端原标核对","rows":["N1","N2"],"columns":["一端原标","另一端原标"],"matchRow":true}}
```

仅在每列均应与行首编号完全相同时使用 `matchRow:true`。测量值、实际针号、复核人或日期等字段省略此项，写明判定依据，由操作者核对并逐行勾选。非空检查无法核定数值合格性、授权或身份。记录为空或只写待测不能算通过。任何更改都会撤销该行确认。带核对表的手册允许跳页预览，需按序确认，前步撤回会取消后续验收。导出的文本包含记录、逐行确认状态和备注。浏览器存储仅限当前设备。

## 对已有三维手册增加纸版

Python 在临时副本中导入 `scripts/build.py`，用 `load_data(src)` 读取 JSON 文件以检查重复键并保留十进制精度。`pages(data,base)` 核对物料后返回完整的静态 HTML 片段和三维描述列表。`src` 和 `base` 分别为输入文件与所在目录的 Path。将片段插入原页面 body 末尾，合入 `scripts/style.css`。原交互部分加独立容器。在 screen 且交互已启动时隐藏 `#am-book`，在 print 时仅隐藏原交互容器，让 `.am-page` 依次排版。无 JS 时显示静态全册。用 `window.print()` 调起浏览器默认打印。资源大时用 SVG symbol、片段复用或低分辨率纸版素材。若和原样式冲突，限定样式范围。

## 交付前检查

`--check` 读取素材并检查总览、工序、物料、对话痕迹和机械动作，不写成品。含 `overview` 的命令行构建自动执行同样检查。旧数据直接构建只作兼容预览。基础模式使用 Python 接口时先调用 `review(data)`，再用 `build(data, base)` 生成整册。`pages()` 仅返回基础工序片段和投影模型。详细 `view` 必须按 `studio.md` 定稿。按 `editorial.md` 复核插图文字、接口、对位方向与验收条件，再按 `review.md` 做独立验收。

1. 关闭网络打开本地 HTML。桌面检查上一步、下一步、目录、回放、旋转、缩放、确认、撤消、刷新、导出和照片放大。手机模拟触摸点击，检查 360、390 宽和横屏，验证 `document.documentElement.scrollWidth <= innerWidth`。关闭 JS，检查第一步至最后一步仍可阅读。字幕和按钮不遮挡定位点。示意图与真实步骤逐一相符。
2. 在允许环境用 Chromium 原生打印，A4、100%、关闭页眉页脚。可用 `page.pdf({path:'manual.pdf',preferCSSPageSize:true,printBackground:false,displayHeaderFooter:false})`。如无浏览器驱动可用 Chrome 的 `--headless --no-pdf-header-footer --print-to-pdf=绝对路径 file:///绝对路径`。避免对未审查 HTML 执行脚本。使用新的临时浏览器配置，勿携带账户。
3. `pdfinfo` 检查尺寸页数，`pdftotext -layout` 按换页分隔后对照每个标题和记录区。抽看首尾、密集页及所有异常页。检查黑白打印的文字和图号，内容超页先拆工序，不要截断警告、缩小到看不清或只打印当前画布。未获实物验证时说明现场检查点。
