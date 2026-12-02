# prepared字段说明

本文件说明 `prepared/统计.json` 中由程序生成的字段。字段缺失或值为 `null` 表示接口未提供或无法计算，不等于业务结果为零。

## 通话规模与时长

| 字段 | 含义 | 单位与说明 |
| --- | --- | --- |
| `calls_total` | 接口 `totalCallCount` | 通话数 |
| `answered_calls` | 接口 `answeredCallCount` | 应答通话数；不自动等于有效销售通话 |
| `longer_calls` | `30-60秒`、`60-120秒`、`120秒以上`三档合计 | 通话数；不含`30秒以下` |
| `duration_total_raw` | 接口原始总通话时长 | 保留原始时分秒文本 |
| `duration_total_seconds` | 程序将总时长转换后的秒数 | 原值无法解析时为`null` |
| `duration_average_seconds` | 接口 `averageCallDuration` | 直接使用接口值，不自行推定分母 |
| `interface_over_ten_seconds` | 接口 `callCountOverTenSeconds` | 仅保留接口字段，不用于当前三阶段漏斗 |

## 通话分布

| 字段 | 含义 |
| --- | --- |
| `call_type.呼入` | 接口呼入通话数 |
| `call_type.呼出` | 接口呼出通话数 |
| `duration_bands` | 接口各时长档名称及通话数，沿用接口原名 |
| `time_period` | 接口各时间段名称及通话数，沿用接口原名 |

## 客户指标

`customer_metrics` 保存接口返回的客户口径指标，不得与通话数混用：

| 原接口字段 | 含义 |
| --- | --- |
| `customerCount` | 接口客户总数 |
| `employeeCount` | 接口员工数 |
| `lowIntentCustomerCount` | 接口低意向客户数 |
| `mediumIntentCustomerCount` | 接口中意向客户数 |
| `highIntentCustomerCount` | 接口高意向客户数 |
| `wechatConsentCustomerCount` | 接口同意添加微信的客户数；不等于已经添加成功 |

接口没有声明低、中、高意向是否互斥且穷尽时，不自行相加补出未知客户数，也不将其接到通话漏斗之后。

## 三阶段漏斗

`funnel` 只表示以下三项接口统计：

1. 总通话；
2. 应答通话；
3. 除`30秒以下`外其余三个时长档合计。

| 字段 | 含义 |
| --- | --- |
| `labels` | 三阶段名称 |
| `counts` | 三阶段原始数量 |
| `overall_ratios` | 各阶段数量除以总通话数 |
| `adjacent_conversion` | 相邻阶段后项除以前项 |
| `adjacent_loss` | `1 - adjacent_conversion` |

阶段减少不是已经证实的客户流失或话术问题。数量不单调、分母为零或字段缺失时，相邻比例为 `null`。

## 来源与限制

| 字段 | 含义 |
| --- | --- |
| `source` | 当前固定为 `overview` |
| `limitations` | 程序在转换时发现的口径、缺失或一致性限制 |
| `unclassified_tags` | 标签用途配置无法识别的标签名；存在时才生成 |

`prepared/02-标签统计分析.json` 的覆盖数、等级/区间计数及枚举统计使用标签接口口径，详细规则见第二章提示词。03和05专题JSON是抽样材料，不是总体分布。

完整SQL图表数据独立保存在`chart_data/`，不得回填、补齐或覆盖本文档定义的接口统计字段。`prepare`只生成两份模型可读的确定性精简副本：

- `prepared/SQL聚合分析/02.json`：标签非空覆盖量，以及白名单内少量标签与意向率关系；从事职业只保留按数量排序的Top10。
- `prepared/SQL聚合分析/03.json`：客户意向档计数和加微标签记录与客户意向档。

两份文件均标明SQL业务池口径、来源查询、缺失数据集和限制。任务1、任务7分别在对应章节开始时读取；其他章节不读取。字段、SQL编号与口径见[图表数据说明](图表数据说明.md)。
