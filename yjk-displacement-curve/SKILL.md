---
name: yjk-displacement-curve
description: 从YJK结构分析结果生成直观清晰的层间位移角曲线网页。当用户提到YJK层间位移角、位移角曲线、wdisp.out、结构分析结果可视化、双模型位移角对比时使用此技能。该技能会解析一个或多个设计结果目录中的wdisp.out，生成支持工况切换的单模型或双模型对比曲线页面。
---

# YJK 层间位移角曲线生成技能

此技能用于解析 YJK 的 wdisp.out 文件，并生成离线可直接打开的层间位移角曲线网页。

## 适用场景

1. 从单个 YJK 工程生成层间位移角曲线。
2. 对比两个或多个模型在相同工况下的层间位移角曲线。
3. 重生成或优化 web/index.html 与 web/displacement_data.json。

## 输入文件

默认搜索路径：

```text
**/设计结果/wdisp.out
```

约束：

1. 使用 gb18030 编码读取。
2. 工况名称根据工况编号映射为中文名称。
3. 每个工况每层取最大层间位移角。

## 输出文件

始终输出到工作目录的 web 目录：

1. web/displacement_data.json：标准化后的数据结果。
2. web/index.html：内嵌 JSON 数据的图表页面，可直接双击打开。

## 执行方式

优先使用脚本，不要手写解析逻辑：

```bash
python .claude/skills/yjk-displacement-curve/scripts/parse_wdisp.py .
```

如果用户指定某个 wdisp.out 文件，也可以直接传入该文件路径。

## 处理规则

1. 只找到 1 个 wdisp.out 时，生成单模型页面。
2. 找到 2 个及以上 wdisp.out 时，生成多模型对比页面。
3. 同一模型、同一工况、同一楼层有多个记录时，取最大值。
4. 楼层按从小到大排列。
5. 位移角从 1/300 形式换算为小数展示。
6. 对比模式下，相同工况在同一张图中展示，不同模型用不同颜色区分。

## 页面要求

页面应偏工程图表汇报页，而不是普通渐变卡片页。必须具备：

1. 标题区：展示项目名称与当前模式。
2. 工况切换下拉菜单：支持全部工况和单一工况。
3. 主图表：X 轴为位移角小数值，Y 轴为楼层号。
4. 参考限值线：显示 1/300 的竖向参考线。
5. 摘要信息：至少展示当前视图的最大位移角、控制楼层、系列数量。
6. Tooltip：同时显示小数值和 1/n。
7. 图例：对比模式下能明确识别不同模型名称。

## 标准化 JSON 结构

```json
{
  "metadata": {
    "mode": "single|compare",
    "projectNames": ["高层办公楼_01", "高层办公楼_02"],
    "projectLabel": "高层办公楼_01 vs 高层办公楼_02",
    "generatedAt": "2026-03-10 12:00:00",
    "caseCount": 18,
    "maxFloor": 12,
    "limitRatio": 300,
    "limitValue": 0.0033333333333333335
  },
  "cases": [
    {
      "key": "20|X 方向地震作用",
      "id": "20",
      "name": "X 方向地震作用"
    }
  ],
  "series": [
    {
      "seriesKey": "20|X 方向地震作用|||高层办公楼_01",
      "caseKey": "20|X 方向地震作用",
      "caseId": "20",
      "caseName": "X 方向地震作用",
      "model": "高层办公楼_01",
      "maxValue": 0.003236,
      "maxFloor": 9,
      "points": [
        { "x": 0.002341, "y": 12, "ratio": 427 }
      ]
    }
  ]
}
```

## 参考文件

1. 解析脚本：.claude/skills/yjk-displacement-curve/scripts/parse_wdisp.py
2. 页面模板：.claude/skills/yjk-displacement-curve/references/html_template.html

应优先复用这两个文件，而不是重新写一套解析与页面代码。

## 验证清单

1. web/index.html 可直接打开。
2. web/displacement_data.json 存在且结构正确。
3. 工况切换可用。
4. 对比模式下，相同工况的不同模型在同一图中展示。
5. 页面中存在 1/300 参考线。
6. 楼层顺序、摘要信息和图例清晰可读。