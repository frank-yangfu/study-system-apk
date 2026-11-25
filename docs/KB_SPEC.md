# 全学段题库生成规范（KB_SPEC）

> 目标：覆盖小学一年级到高三，9 个学科。所有内容必须符合本规范，否则校验不过。

## 1. 输出位置与命名

每册一个文件：`data/kb/<学科拼音>_<book_id>.json`

| 学科 | 前缀 | 例 |
|---|---|---|
| 数学 | math | kb/math_1a.json |
| 语文 | yuwen | kb/yuwen_1a.json |
| 英语 | yingyu | kb/yingyu_3a.json |
| 物理 | wuli | kb/wuli_8a.json |
| 化学 | huaxue | kb/huaxue_9a.json |
| 生物 | shengwu | kb/shengwu_7a.json |
| 历史 | lishi | kb/lishi_7a.json |
| 地理 | dili | kb/dili_7a.json |
| 道德与法治 | daode | kb/daode_7a.json |

## 2. 文件结构

    {"meta": {"subject": "数学", "book_id": "1a", "stage": "小学", "version": "2.0.0"},
     "knowledge_points": [ ... ],
     "questions": [ ... ]}

## 3. 知识点字段（与现有题库一致，不可少）

id / name / subject / stage / grade / book_id / chapter_no / chapter / section /
prerequisites / xining_exam_frequency / xining_tag / mastery_threshold /
must_know / confusions / typical_types / mastery_signs

- id 规则：**cnm_<学段码>_<学科slug>_<book_id>_<chapter_no>_<序号>**；学段码 p=小学 j=初中 s=高中
- 学科 slug：math / yuwen / yingyu / wuli / huaxue / shengwu / lishi / dili / daode
- 例：`cnm_p_math_1a_1_1`（小学数学一年级上册第 1 章第 1 点）
- ⚠️ **必须带学科 slug**：不同学科共用 book_id（数学 1a、语文 1a），不带 slug 会与别的学科撞车
- chapter_no 册内从 1 开始；chapter 写「第一单元 …」或「第一章 …」
- prerequisites 可跨册引用，但被引用 id 必须存在；不确定就留空数组
- xining_exam_frequency: high / mid / low

## 4. 题目字段

id / kp_id / type / stem / options / answer / explanation / difficulty / is_diagnostic / error_focus / tags

## 5. 硬性要求（逐条检查）

1. 题干必须完整具体，遮住选项也知道在问什么。禁止「下列说法正确的是（ ）」这类空壳题干。
2. 题干必须含具体数字/具体词句/具体材料。
3. 每题 explanation 3-4 条，每条 <= 60 字，至少 2 条含具体内容（数理化含算式；语文英语含原文或具体字词）。
4. type 只能是 single（4 选项，答案在选项内）/ fill（无选项，answer 给全部可接受写法）/ judge（选项固定 正确/错误）。
5. 每个知识点 3-4 题，至少 1 题 is_diagnostic=true。
6. error_focus 只能是 concept_confusion|calculation_slip|careless_reading|strategy_error|knowledge_gap。
7. difficulty 1-5。
8. 内容必须正确：数学逐题验算；语文默写必须原文；英语语法正确；历史年份人物准确。

## 6. 各学科题型约定

| 学科 | 选择题考什么 | 填空题考什么 | 判断题考什么 |
|---|---|---|---|
| 数学 | 计算/概念辨析 | 计算结果、公式 | 命题真伪 |
| 语文 | 字音字形、词义、古诗文理解、阅读 | 默写、字词、名著 | 文学常识 |
| 英语 | 语法选择、词汇辨析、情景交际 | 词形变化、短语 | 语法规则正误 |
| 物理 | 概念、公式应用、实验 | 计算结果、单位 | 物理规律正误 |
| 化学 | 物质性质、方程式、实验 | 化学式、方程式 | 实验操作正误 |
| 生物 | 结构与功能、生理过程 | 名词术语 | 生命现象正误 |
| 历史 | 事件时间、人物、影响 | 年代、人物、事件 | 史实正误 |
| 地理 | 地形气候、区域特征 | 地名、数据 | 地理规律正误 |
| 道德与法治 | 概念、法律条文、情景判断 | 术语 | 行为正误 |

## 7. 每册体量

- 小学：8-12 个知识点，每点 3 题，约 30 题
- 初中：10-14 个知识点，每点 3-4 题，约 40 题
- 高中：12-16 个知识点，每点 3-4 题，约 50 题

宁可少而精，不要多而滥。

## 8. 自检

写完必须跑：python tests/validate_kb.py data/kb/<文件>.json
全绿才算完成。