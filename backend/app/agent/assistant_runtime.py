"""Runtime facts are obtained only when requested, never as ambient prompt data."""
import re
from datetime import timedelta, timezone


def clock_question(question):
    text = re.sub(r"[\s，,。.!！?？]", "", question)
    if text in {"今天几号", "今天是几号", "今天多少号", "今天几月几号", "今天是什么日期", "今天的日期"}:
        return "date"
    if text in {"今天星期几", "今天是星期几", "今天周几"}:
        return "weekday"
    if text in {"现在几点", "现在几点了", "现在是什么时间"}:
        return "time"
    return None


def read_clock(clock):
    instant = clock()
    if instant.tzinfo is None:
        raise ValueError("runtime_clock_timezone")
    local = instant.astimezone(timezone(timedelta(hours=8)))
    return {"date": local.date().isoformat(), "time": local.strftime("%H:%M:%S"),
            "weekday": "星期" + "一二三四五六日"[local.weekday()], "timezone": "Asia/Shanghai"}


def procurement_help(runtime_context=None, historical_context=(), *, unmatched_rule=False, review_entry=False):
    """Known display types; model-written 'help' cannot carry supplier facts."""
    if review_entry:
        return "请点击“正式核验”，在核验准备中核对已确认要求和品目资料范围，再点击“开始”。本次聊天没有执行正式核验。"
    if historical_context:
        lines = ["以下为已回读的历史摘录，不能替代当前确认要求或供应商证据："]
        for row in historical_context:
            identity = "用户原话" if row.get("part") == "question" else "历史答复/讨论"
            text = row.get("text", "")
            lines.append(f"{identity}：{text}" if len(text) <= 500 else f"{identity}较长，请打开原历史消息查看。")
        return "\n".join(lines)
    if runtime_context:
        return (f"当前为{runtime_context['date']} {runtime_context['weekday']} {runtime_context['time']}（北京时间）。"
                "交期需核对起算事件和自然日/工作日口径，请提供要求与承诺的原文。")
    prefix = "本次清单查询未匹配指标，请补充品目或指标名称。" if unmatched_rule else "你好，我可以帮助核对采购资料、解释要求和整理清单候选。"
    return prefix + "资料问题请说明品目和关注项；完整审查请使用“正式核验”入口，先核对要求及资料范围再开始。"
