# app2 预处理

这里集中放置标签清洗、统计加工、抽样和章节材料准备代码。只处理已经取得的数据，不建立数据库连接，不调用模型。

## 文件职责与阅读顺序

| 文件 | 职责 | 主要入口 |
|---|---|---|
| `__init__.py` | 对采集和离线脚本提供统一导入入口 | `prepare_materials` 等公共函数 |
| `input_materials.py` | 准备流程：读取来源、抽样、关联ASR/detail、组织共享案例、输出prepared | `prepare_materials(run_dir)` |
| `tag_policy.py` | 标签用途分类、姓名过滤、原值聚合、第二章规范化后的通话去重计数 | `usable_records`、`aggregate_tags`、`prepare_tag_statistics` |
| `tag_normalization.py` | 解析员工等级、员工沟通占比、购买意向类别和预算数字 | `normalize_tag` |
| `topic_materials.py` | 按专题合并样本、每通格式化为字符串、输出专题及引用映射、归档旧材料 | `prepare_topics` |

`resources/topic_routes.json`仍在上一级资源目录，保存专题路由、标签用途及第二章加工规则。模块按自身位置定位配置，不依赖当前工作目录；不要在Python中复制一份标签名单。

## 两条调用路径

完整采集：

```text
collect_stages.py
  → 数据库六阶段查询，保存来源记录
  → preprocessing.tag_samples：每tag选N通，ASR查询取样本并集
  → 退出数据库连接
  → preprocessing.prepare_materials
      → 标签用途过滤与共享案例关联
      → tag_policy.prepare_tag_statistics → tag_normalization.normalize_tag
      → topic_materials.prepare_topics
      → prepared中的统计、专题文本、案例与来源映射
```

离线重建：

```text
prepare_inputs.py --run-dir <已有运行目录>
  → preprocessing.prepare_materials
  → 同一套prepared生成逻辑，不重新取数
```

脚本采用统一公共入口：

```python
from apps.auto_weekly2.preprocessing import prepare_materials
```

## 配置与输出口径

- 新采集的每tag上限由`.env`中`AUTO_WEEKLY2_TAG_ASR_SAMPLES`控制，默认10，必须为正整数。采集时写入manifest；离线重建使用该次记录，历史无记录按10。
- 标签非空、duration>10、每tag按call_id排序取前N通；专题取并集，不按专题再次截取或拆批。姓名不统计、不覆盖、不抽样。
- 长文本标签只供案例分析，不逐条计数；第二章只保留分布类。已有时长、时段、有效通话主表统计不重复列tag。
- 第二章先规范值、后按call_id去重；异常原值单列，不填成0。等级取原标签分类，预算不推断单位，tag意向不覆盖detail正式评分。
- 每专题JSON只有元数据和文本；文本是数组，每通一个字符串。ASR片段、已有分析和建议分区保留，不把建议当原话。
- 专题文本没有数据库ID，引用映射用于回查和跨专题去重。共享案例、来源映射和归档不默认整份输入模型。
- 原始来源文件不改写；旧专题材料归档，当前活动入口以索引为准。

## 运行与验证

在项目根目录运行：

```bash
.venv/bin/python scripts/auto_weekly2/prepare_inputs.py \
  --run-dir outputs/auto_weekly2_collection/20261110T094147-7b7f5aad
bash scripts/auto_weekly2/check.sh
```

完整采集参数、数据库取数顺序、各章节输入见 [COLLECTION.md](../../../scripts/auto_weekly2/COLLECTION.md)。本目录的离线测试通过不等于数据库或模型已验证。
