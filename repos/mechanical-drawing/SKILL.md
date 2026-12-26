---
name: mechanical-drawing
description: 从 STEP、build123d 等模型生成或复核机械零件图、加工图和中文标注。仅有几何时交付审阅图，按有据可查的设计要求和批准状态决定能否用于加工。Use for technical drawings, sections, dimensions and drawing reviews from CAD models.
---

# 机械工程图

交付可检查的 PDF 和预览 PNG，按需要保留源模型、制图参数及可编辑矢量文件。优先沿用项目模板、语言、投影法和图号规则。

## 先判断能交付什么

- **只有 STEP 几何**。核对零件、模型版本、单位和方向后即可制作审阅图。每张标明“仅供审阅，禁止加工”，列出待确认项。尺寸可来自已核对的几何，不从颜色、文件名、尺寸小数位或相近零件推断材料、公差、配合、粗糙度、热处理、螺纹或密封要求。
- **有设计依据**。检查现行图样、合同、设计记录和模型中的产品制造信息（PMI），确认对应零件和版次。按来源逐项记录功能面、基准、关键尺寸、配合、一般公差、表面要求及特殊工艺。发生冲突时注明冲突位置与依据，先完成无争议部分。
- **准备送厂**。核对每张图的技术要求、修订状态、审核记录和下方清单。缺少影响加工或检验的要求、有未解决的错误或未经项目规定的审批时，保持审阅状态。不得代签、虚构批准日期或自行宣布旧版作废。交付图纸不包含向厂商发送文件的授权。

## 标准和标注

以项目指定的标准、版次和适用范围为准。旧图复刻保留指定版本和原有含义，更新设计时逐项确认是否改用新标准。

- 视图和线型可查 ISO 128，尺寸标注查 ISO 129，投影查 ISO 5456，图幅与图框查 ISO 5457，标题栏数据查 ISO 7200。采用国标时核对相应 GB/T 条款和项目模板。审阅图未指定时优先 A4/A3、第一角投影，清楚标出投影法并检查视图位置。
- **分别确认一般尺寸公差与几何要求**。不得默认套用 `ISO 2768-mK`。其中 K 涉及的 [ISO 2768-2:1989](https://www.iso.org/standard/7749.html) 已撤销，[ISO 22081:2021](https://www.iso.org/standard/72514.html) 不直接继承 K 级数值。GB/T 1804 的 m 级不能代替整套 mK 要求。
- **表面结构**。新设计涉及轮廓法标注时核对 [ISO 21920-1:2021](https://www.iso.org/standard/72196.html) 或项目指定标准。[ISO 1302:2002](https://www.iso.org/standard/28089.html) 已撤销。逐面确认参数、数值、单位与适用条件，不凭经验补写 Ra。

## 工具与最小审阅示例

先确认执行环境允许相应的 CAD 处理和渲染。记录实际工具版本、输入版次和运行参数。优先使用已验证的 [draftwright](https://github.com/pzfreo/draftwright) 环境。下例按 0.6.1 的 `render --help` 和 `spec_schema` 编写。只在独立输出目录使用，先确认 `part.step` 是目标单件，单位已核实，输出名不会覆盖旧图。

```bash
draftwright --version
draftwright render part.step --spec review.json --size A4 \
  --title 'REVIEW ONLY - DO NOT MANUFACTURE' --material 'TBD' \
  --tolerance 'TBD' --approved-by '-' --formats pdf,png -o review
```

示例 `review.json` 仅设置审阅提示和投影法。

```json
{
  "schema": "draftwright.spec/3",
  "sheet": {"projection": "first"},
  "notes": [{"id": "n:1", "text": "REVIEW ONLY - DO NOT MANUFACTURE"}]
}
```

检查最终页面和工具自动生成的标注，移除没有设计依据的默认值，把 `TBD` 对应项列入待确认清单。图幅容不下时调整图幅、比例或分张。对装配体先核对 `draftwright parts` 结果，再按零件身份选择 `--part`。

可按项目选用 [build123d-techdraw](https://github.com/szubster/build123d-techdraw) 或 FreeCAD TechDraw。先查当前版本与 build123d、OCP、CadQuery 的依赖兼容性和执行条件。版本冲突时单独建环境，对照同一零件验证后再换工具。保留已有 CAD 环境，不就地升级互斥依赖。

## 复核与中文交付

1. 对照几何复核剖切位置、剖面线、中心线、孔系、台阶、槽宽槽深、凸环和功能面。特别核实密封槽是否被自动识别为沉孔。按真实特征修正源标注或生成参数，再重新出图。保留修改依据。
2. 优先使用包含所需中文字形和工程符号的字体。若引擎不支持中文，可按实际字宽预留区域，在源模板或后处理脚本中用 PyMuPDF 嵌入字体并重排，按需做字体子集化。项目已有的 `parts_meta.py`、`overlay_cn.py` 等属于项目工具，本技能不附带它们。禁止用白块遮住尺寸线、剖面线或其他标注。
3. 按图意翻译 `THRU`（通孔）、`SECTION`（剖视）、`DETAIL`（局部放大）等。逐字核对 `⌀`、`±`、`≤`、深度、沉孔和螺纹符号。遇到缺字先换字体或按适用规范重新标注，不全局替换成相似字符。
4. 检查 `problems` 和实际图面。逐条处理 `fix_before_printing`、`text_glyph_missing`、漏标、未识别特征和延长线穿越。若问题仅涉及已替换的中间占位符，记录最终图核验依据。未解决项保留在问题清单中。
5. 核对尺寸与基准链、孔径和孔位、螺纹和配合、单位与比例、标题栏、技术要求、数量和版本。放大检查矢量 PDF，并按目标图幅检查排版、打印边界、文字可搜索性及 PNG 一致性。交付时注明用途、已核实依据、待确认项和未执行的检查。
