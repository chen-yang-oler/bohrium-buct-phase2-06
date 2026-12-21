# 现场文件的用法

准备顺序为工作单、模型候选、候选复读、成品复查。绝对坐标取自原图。下列片段只展示结构，不带入真实任务。

## 工作单

一处局部英文修改可这样写 `brief.json`。示意中允许非目标区域存在不影响内容的像素差，同意原样交付真实候选。若任务要求零差异，保留默认 `exact`。原图相对路径按工作单所在目录解释。

~~~json
{
  "original": "/input/original.png",
  "language": "en",
  "expected_count": 1,
  "mode": "verbatim",
  "outside_policy": "visual",
  "style_note": "Keep the existing dark blue sans-serif weight, original size and letter case.",
  "labels": [
    {"id":"a","location":"below the left sensor","box":[20,180,304,242],
     "old":"Refernce 25 μm","en":"Reference 25 μm","preserve":["25 μm"]}
  ]
}
~~~

- 语言可为 `zh`、`en`、`bilingual_zh_en`、`bilingual_en_zh`。按语言填 `zh` 和／或 `en`，双语默认换行。获准并排时可设 `separator` 为单个空格。不要把公式的脚标压成普通数字。
- 有 `terms.json` 时，先查看原始结构，工作单根部给 `"terms":"/input/terms.json"`。每个改字位置用 `ref` 指向真实值。假设词表有 `{"pairs":[{"source":"Inlet","cn":"入口"}]}`，对应位置可写 `{"id":"in-a","old":"Inlet","box":[10,20,90,56],"ref":{"old":"/pairs/0/source","zh":"/pairs/0/cn"}}`。若词表是键值表 `{"Inlet":"入口"}`，用 `"ref":{"zh":"/Inlet"}`。JSON 指针内的斜杠和波浪号写作 `~1` 和 `~0`。目视核对原词与目标属于同一对；同一术语出现多处可以复用指针，位置与 ID 各不相同。已有直接文本与引用冲突时停止。
- 单独删除用 `{"id":"note-a","old":"仅待删文字","op":"delete","box":[10,80,192,124]}`。不要填占位词或把自然语言删除说明写回图中。正文和阈值共用一行时，用完整旧行和精确保留行，不能把整行删掉。
- `protect` 是必须逐像素保持的矩形列表。不能与任一文字框相交。`preserve` 保护完整量或术语，`preserve_by_language` 逐语种核对，写法如 `{"zh":["15 μs"],"en":["15 μs"]}`。`nobreak` 可列须整行排入的完整公式和英文词组。
- 把原始位置数、原文、词表对应项和字体限制在修改前确认。程序锁定工作单及原始文件，无法判断首次抄录是否齐全。重做时要回到工单核对，不自行更改批准内容。`model_required` 默认为 true，正式生图任务必须保留。false 仅供不要求模型的离线排版单测。

## 复读

确认词表含原文时，可以只给 `ref.old` 而不再抄写 `old`。同时写二者时必须一致。候选尺寸与原图不同，`candidate-crops` 下只提供两幅整图缩略图。此时应另开候选原件放大检查，不能按原坐标取块，也不能把整图强行拉伸后通过复核。

`prepare.py --review` 生成与候选和已批准区域绑定的空白记录。保留原来的摘要值。仅填写真实观察。例如核对通过的某个位置有 `"observed":{"a":"实际读到的整句"}` 和 `"checks":{"a":{"legible":true,"no_clipping":true,"graphics_intact":true}}`。删除的 `observed` 为空字符串，用 `removed` 替代 `legible`。按原件交付时，须另在整幅图复核后填写 `full_figure_intact`。改字区域错位、画布不一致或图形变化时不要接受。候选同尺寸也要重新看图。

## 权限与排版

下列权限只根据真实工单填写。不能因为程序支持就擅自启用。工作单使用 `allow_composite` 授权核准的模型裁块，`allow_flat` 授权已确认纯色文字区的精排。`plan.json` 只选择获准模式与交付路径。

| mode | 操作与限制 |
|---|---|
| verbatim | 原始模型 PNG，画布对齐。输出和候选字节相同。默认框外像素一致，允许视觉核验时设 outside_policy 为 visual。 |
| model | 仅复制已核准的模型文字块，须允许合成。框外保留全通道数据。 |
| typeset | 仅在确认纯色的文字区重新排版。须允许局部精排。全部未用候选时在 review.json 记录 rejection_reason。 |
| hybrid | 给 plan.json 的 methods 按位置指定方式，例如 `{"a":"model","b":"typeset"}`。每处都要指定，权限分别检查。 |

平底排版的允许参数可放在工作单根部或各位置。使用六位颜色码确认 `background`，按原图设 `color`、`weight`、`min_px`、`max_px`、`padding`、`align`（left、center、right）。字号必须遵守实际字体规范。`font_file` 指定固定文件，`font_files` 或 `font_candidates` 按顺序给多种获准字体。优先覆盖全文的字库，否则按缺字换用许可字库。严格单字体设 `single_font` 为 true。给一排文字相同的 `group` 即可等字号，在等高同排、行数一致的框中尽量等基线。程序按实测宽度做换行，保留显式换行，支持 Unicode 上下标，不解析 LaTeX。`line_gap` 以字号为单位。 

排版边缘有深色像素时先缩小框避开图形，旧字被截断则往另一方向调整。背景有线条、图标或渐变时拒绝平涂。边界检查无法识别框内被整个圈住的小图标，应人工检查完整文字区。低于 3∶1 是本地对比度保护值。无法按给定规范排入，先调整许可留白、分行和字库，再请图像模型重做。不得擅自更改已确认的术语和单位。

## 交付映射

默认输出为 `figure.png` 和 `labels_check.json`，以及包含案例标识和相对路径的 `result.json`。核对文件中 `labels` 列出逐位置的 ID、原文、目标、像素框、操作、核验依据和实际变化，`pixel_audit` 记录最终框外差异，`candidate_audit` 单独记录模型候选。`verified` 只说明所选的程序检查和已有复读证据一致，裁图本身仍需复看。报告中的第 1 项可回看工作目录 `audit/001.png`，上方为原图，下方为成图。

若有额外契约，按实际要求在 plan.json 中指定 `output`、`check_output`、`bind` 或 `file_map`。如 `"bind":{"label_rows":"$.checks.labels","image_ref":"$.figure"}` 可按要求映射真实值。`strict_result` 限定输出键，`strict_files` 以明列的文件清单为准。脚本退出码 0 表示程序检查完成，1 表示错误，2 表示有待处理问题。只对通过的输出执行选择复制，不能覆盖已有交付。

在不含任何比赛材料的空目录试跑 `python3 demo.py 新目录`，检查工作单、分行、输出和再次复核。此示例仅测试本地排版。
