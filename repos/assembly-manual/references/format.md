# 编写与自检

在临时目录创建项目输入文件。最小完整例子见 `../examples/stand.json`。命令行示例中的 S 为技能实际路径。输出路径须尚不存在。

```bash
S="$HOME/.agents/skills/assembly-manual"
python3 "$S/scripts/build.py" "$S/examples/stand.json" /tmp/stand-example.html
python3 "$S/scripts/build.py" ./manual.json ./manual.html
```

## 输入

- 顶层 `title`、`version` 定义标题和进度命名空间。改变步骤或顺序时更新版次。`parts` 以原清单编号为键，每项有 `name`（含关键规格）、`total`（单台清单总量）、`unit`（单位）、`use`（一句用途），选填 `photo`（相对 JSON 的本地 JPEG、PNG、WebP 或自绘 SVG）。避免重复内联大照片，建议先压到合适分辨率。只嵌入可公开给操作者的图，不嵌入凭据、外链脚本或未审查的 SVG。
- `steps` 是有序列表。每步用 `title`、`why`、`tools`、`warning`、`actions`（字符串数组）、`pass`，选填 `phase`、`caption`。`parts` 按料号列出本步用料和去向。清单外的已有组件、前置条件可写在 `other`，文字备注不参与计量。
- `scene` 是由长方体和竖圆柱组合的局部装配图。`shape` 默认 box，也可用 cylinder。`at` 代表装好时中心 [右,上,前]。`size` 为 [宽,高,深]，圆柱两横向数值用直径。`offset` 是从装好状态移向拆开状态的增量，默认不动。`color` 用 #rrggbb，`label` 简短，建议不超过 5 汉字，最多标注 6 处。每步活动件应有对应位移，装配路径要合理。多个组件前后相交、螺孔、线缆或复杂约束要用专用图形，不要用错位矩形代替。此内置投影采用面深度排序，需目视检查遮挡和标注。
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

## 对已有三维手册增加纸版

Python 在临时副本中导入 `scripts/build.py`，用 `load_data(src)` 读取 JSON 文件以检查重复键并保留十进制精度。`pages(data,base)` 核对物料后返回完整的静态 HTML 片段和三维描述列表。`src` 和 `base` 分别为输入文件与所在目录的 Path。将片段插入原页面 body 末尾，合入 `scripts/style.css`。原交互部分加独立容器。在 screen 且交互已启动时隐藏 `#am-book`，在 print 时仅隐藏原交互容器，让 `.am-page` 依次排版。无 JS 时显示静态全册。用 `window.print()` 调起浏览器默认打印。资源大时用 SVG symbol、片段复用或低分辨率纸版素材。若和原样式冲突，限定样式范围。

## 交付前检查

1. 关闭网络打开本地 HTML。桌面检查上一步、下一步、目录、回放、旋转、缩放、确认、撤消、刷新、导出和照片放大。手机模拟触摸点击，检查 360、390 宽和横屏，验证 `document.documentElement.scrollWidth <= innerWidth`。关闭 JS，检查第一步至最后一步仍可阅读。字幕和按钮不遮挡定位点。示意图与真实步骤逐一相符。
2. 在允许环境用 Chromium 原生打印，A4、100%、关闭页眉页脚。可用 `page.pdf({path:'manual.pdf',preferCSSPageSize:true,printBackground:false,displayHeaderFooter:false})`。如无浏览器驱动可用 Chrome 的 `--headless --no-pdf-header-footer --print-to-pdf=绝对路径 file:///绝对路径`。避免对未审查 HTML 执行脚本。使用新的临时浏览器配置，勿携带账户。
3. `pdfinfo` 检查尺寸页数，`pdftotext -layout` 按换页分隔后对照每个标题和记录区。抽看首尾、密集页及所有异常页。检查黑白打印的文字和图号，内容超页先拆工序，不要截断警告、缩小到看不清或只打印当前画布。未获实物验证时说明现场检查点。
