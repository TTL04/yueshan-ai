import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI


load_dotenv(Path(__file__).with_name(".env"))

NEMOTRON_URL = os.getenv("NEMOTRON_URL", "http://localhost:30701/v1")
NEMOTRON_MODEL = os.getenv("NEMOTRON_MODEL", "nemotron")


def _format_rate(part: int, total: int) -> str:
    if total == 0:
        return "0.0%"
    return f"{part / total * 100:.1f}%"


def _format_dish_stats(summary: dict) -> str:
    items = summary.get("dish_stats", [])
    if not items:
        return "暂无各菜表现数据"

    return "；".join(
        f"{item['name']} {item['count']}份/合格{item['pass']}份/均分{item['avg_score']}"
        for item in items
    )


def _clean_reason(reason: str) -> str:
    text = str(reason or "").replace("溅溅", "飞溅").strip()
    if not text:
        return "未记录原因"

    keywords = []
    mapping = [
        ("盘边", "盘边不洁"),
        ("锅沿", "锅沿不洁"),
        ("油渍", "油渍"),
        ("汤汁", "汤汁飞溅"),
        ("酱汁", "酱汁飞溅"),
        ("摆盘", "摆盘不规整"),
        ("不方正", "主料形态不规整"),
        ("焦", "焦边/色泽异常"),
        ("色泽", "色泽异常"),
        ("散碎", "主料散碎"),
        ("破碎", "主料破碎"),
        ("缺失", "标准项缺失"),
        ("西兰花", "标准匹配异常"),
        ("鱼", "标准匹配异常"),
        ("蟹身", "主料完整度不足"),
        ("切块", "刀工/形态不符"),
    ]
    for key, label in mapping:
        if key in text and label not in keywords:
            keywords.append(label)

    if keywords:
        return "、".join(keywords[:3])
    if "解析失败" in text or "Analyze" in text or "analysis" in text.lower():
        return "模型旧记录异常"
    return text[:16]


def _compact_intercepts(summary: dict, limit: int = 8) -> str:
    items = summary.get("intercepts", [])
    if not items:
        return "无"

    by_dish = {}
    for item in items:
        dish = item.get("dish_name", "未知菜品")
        by_dish.setdefault(dish, {"count": 0, "scores": [], "reasons": []})
        by_dish[dish]["count"] += 1
        by_dish[dish]["scores"].append(float(item.get("score", 0.0) or 0.0))
        reason = _clean_reason(item.get("reason", ""))
        if reason and reason not in by_dish[dish]["reasons"]:
            by_dish[dish]["reasons"].append(reason)

    rows = []
    for dish, data in sorted(by_dish.items(), key=lambda kv: kv[1]["count"], reverse=True):
        avg_score = round(sum(data["scores"]) / max(data["count"], 1), 1)
        reason_labels = []
        for reason in data["reasons"]:
            for label in reason.split("、"):
                if label and label not in reason_labels:
                    reason_labels.append(label)
        reasons = "、".join(reason_labels[:3]) or "未记录原因"
        rows.append(f"{dish}拦截{data['count']}次/均分{avg_score}/问题：{reasons}")
    return "；".join(rows[:limit])


def _top_risks(summary: dict) -> str:
    intercepts = summary.get("intercepts", [])
    if not intercepts:
        return "无明显拦截风险"

    label_counts = {}
    for item in intercepts:
        for label in _clean_reason(item.get("reason", "")).split("、"):
            if label and label != "模型旧记录异常":
                label_counts[label] = label_counts.get(label, 0) + 1
    if not label_counts:
        return "模型旧记录较多，需复核质检链路和出餐标准"
    ranked = sorted(label_counts.items(), key=lambda kv: kv[1], reverse=True)
    return "、".join(f"{label}{count}次" for label, count in ranked[:3])


def build_report_prompt(summary: dict) -> str:
    total = int(summary.get("total_dishes", 0))
    pass_count = int(summary.get("pass_count", 0))
    fail_count = int(summary.get("fail_count", 0))
    pass_rate = _format_rate(pass_count, total)

    return f"""你是一位资深餐饮门店经营顾问。根据当天后厨质检数据，输出给店长看的闭店经营日报。

重要：只输出最终日报，不要输出思考过程、分析过程、推理过程、写作计划，也不要说“好的”“我现在需要”“首先”“接下来”。
第一行必须是：1. 今日销售战报

【今日数据】
日期：{summary.get("date", "")}；总出菜{total}份；合格{pass_count}份；不合格{fail_count}份；合格率{pass_rate}；平均分{summary.get("avg_score", 0.0)}；损耗{summary.get("waste_amount", 0.0)}元。
各菜：{_format_dish_stats(summary)}
拦截摘要：{_compact_intercepts(summary)}
前三风险：{_top_risks(summary)}

请写成三段，段落标题必须分别是：
1. 今日销售战报
2. 品控质量看板
3. 经营管理建议

要求：
- 每段 1-2 句，短而有信息量
- 只能基于以上数据写点评和建议，不能编造外卖、客流、营业额、天气等不存在信息
- 不要修改、编造、四舍五入任何关键数字
- 不要自己计算总出菜数、合格率、损耗金额
- 语言要像真实店长复盘，不要空话，不要“整体稳定”这类与低合格率冲突的套话
- 经营建议要指向后厨动作：盘边/锅沿清洁、摆盘复核、对应菜品标准图复盘、出餐前二次检查
- 不要逐条复述“拦截摘要”，只概括最高风险菜品和前三风险点
- 直接输出三段日报正文，不要输出任何过程说明
"""


def _clean_report_text(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()

    if "</think>" in text:
        text = text.rsplit("</think>", 1)[-1].strip()

    start = text.find("1. 今日销售战报")
    if start >= 0:
        text = text[start:].strip()
        for section in ("1. 今日销售战报", "2. 品控质量看板", "3. 经营管理建议"):
            text = text.replace(f"{section}：", f"{section}\n")
            text = text.replace(f"{section}:", f"{section}\n")
        return text

    fallback_start = text.find("今日销售战报")
    if fallback_start >= 0:
        return text[fallback_start:].strip()

    return text


def _has_complete_sections(text: str) -> bool:
    return all(
        section in text
        for section in ("1. 今日销售战报", "2. 品控质量看板", "3. 经营管理建议")
    )


def _fallback_report(summary: dict) -> str:
    total = int(summary.get("total_dishes", 0))
    pass_count = int(summary.get("pass_count", 0))
    fail_count = int(summary.get("fail_count", 0))
    pass_rate = _format_rate(pass_count, total)
    avg_score = summary.get("avg_score", 0.0)
    waste_amount = summary.get("waste_amount", 0.0)
    dish_stats = _format_dish_stats(summary)
    intercepts = _compact_intercepts(summary)
    top_risks = _top_risks(summary)

    return f"""1. 今日销售战报
{summary.get("date", "")}，今日总出菜数{total}份，合格{pass_count}份，不合格{fail_count}份，合格率{pass_rate}。全场平均品控分{avg_score}，损耗金额{waste_amount}元。

2. 品控质量看板
低分菜集中在{intercepts}。前三风险点为{top_risks}，说明出餐前清洁、摆盘与标准匹配仍是今日主要失分项。

3. 经营管理建议
建议后厨优先复盘被拦截菜品的共性问题，针对摆盘、盘边清洁和出餐前检查建立固定动作；同时保留表现稳定菜品的出餐标准，降低重复损耗。"""


def write_daily_report(summary: dict) -> str:
    """把聚合字典写成三段式经营日报文字。"""
    prompt = build_report_prompt(summary)
    client = OpenAI(base_url=NEMOTRON_URL, api_key="dummy")
    resp = client.chat.completions.create(
        model=NEMOTRON_MODEL,
        messages=[
            {
                "role": "system",
                "content": (
                    "你是餐饮经营日报写作助手。你只能输出最终日报正文，"
                    "不能输出思考过程、推理过程或分析草稿。"
                ),
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.7,
        max_tokens=700,
    )
    report = _clean_report_text(resp.choices[0].message.content)
    if not _has_complete_sections(report):
        return _fallback_report(summary)
    return report


def _sample_summary() -> dict:
    return {
        "date": "2026-07-17",
        "total_dishes": 20,
        "pass_count": 16,
        "fail_count": 4,
        "avg_score": 8.2,
        "dish_stats": [
            {"name": "东坡肉", "count": 10, "pass": 8, "avg_score": 7.9},
            {"name": "砂锅大闸蟹", "count": 10, "pass": 8, "avg_score": 8.5},
        ],
        "intercepts": [
            {
                "timestamp": "19:30",
                "dish_name": "东坡肉",
                "score": 6.8,
                "reason": "盘边有油渍",
                "image_path": "bad_dongpo.jpg",
            }
        ],
        "waste_amount": 180.0,
    }


if __name__ == "__main__":
    summary = _sample_summary()
    print("SUMMARY:")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("\nPROMPT:")
    print(build_report_prompt(summary))

    if os.getenv("SKIP_NEMOTRON", "0") == "1":
        print("\nSKIP_NEMOTRON=1，已跳过 Nemotron 调用。")
    else:
        print("\nREPORT:")
        print(write_daily_report(summary))
