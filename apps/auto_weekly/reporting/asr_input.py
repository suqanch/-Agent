"""ASR 模型输入视图：身份每通一次，片段正文使用可定位的文本行。"""

import json
from copy import deepcopy


def compact_call(sample):
    """不改变本地样本；真实任务、时间和片段元数据仅用于本地原话校验。"""
    return dict(
        call_id=sample["call_id"],
        task_id=sample["task_id"],
        tags=deepcopy(sample["tags"]),
        transcript="\n".join(
            json.dumps([s["segment_id"], s["spk"], s["text"]], ensure_ascii=False)
            for s in sample["segments"]
        ),
    )
