import base64
import json
import os
import re
import sqlite3
import sys

import cv2


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")


MOCK = os.getenv("MOCK", "1") == "1"
DB_PATH = "restaurant.db"
OMNI_URL = os.getenv("OMNI_URL", "http://localhost:30700/v1")


def _load_standard(dish_name: str) -> str:
    conn = sqlite3.connect(DB_PATH)
    row = conn.execute(
        "SELECT standard FROM dishes WHERE name=?",
        (dish_name,),
    ).fetchone()
    conn.close()

    if row:
        return row[0]
    return "无标准，请按常规餐饮标准评判"


def _parse_json_result(raw: str) -> dict:
    try:
        return json.loads(raw)
    except Exception:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if match:
            try:
                return json.loads(match.group())
            except Exception:
                pass

    return {
        "score": 0,
        "pass": False,
        "reason": f"解析失败，原始输出：{raw[:50]}",
    }


def inspect_dish(image_path: str, dish_name: str) -> dict:
    """质检一道菜，返回 {"score": float, "pass": bool, "reason": str}。"""
    img = cv2.imread(image_path)
    if img is None:
        return {
            "score": 0,
            "pass": False,
            "reason": f"图片读取失败: {image_path}",
        }

    img = cv2.resize(img, (512, 512))
    _, buf = cv2.imencode(".jpg", img)
    b64 = base64.b64encode(buf).decode()

    standard = _load_standard(dish_name)

    if MOCK:
        return {"score": 8.5, "pass": True, "reason": "mock结果-外观合格"}

    prompt = f"""你是一位严苛的高端中餐品膳官。

今日审核【{dish_name}】，考核标准：{standard}

请只输出JSON，格式为：{{"score": 数字0-10, "pass": true或false, "reason": "简短评语"}}

不要输出任何其他文字。"""

    from openai import OpenAI

    client = OpenAI(base_url=OMNI_URL, api_key="dummy")
    resp = client.chat.completions.create(
        model="omni",
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{b64}",
                        },
                    },
                    {"type": "text", "text": prompt},
                ],
            }
        ],
        temperature=0,
        max_tokens=100,
    )
    raw = resp.choices[0].message.content.strip()

    return _parse_json_result(raw)


if __name__ == "__main__":
    img_path = sys.argv[1] if len(sys.argv) > 1 else "test.jpg"
    dish = sys.argv[2] if len(sys.argv) > 2 else "东坡肉"

    print(f"测试菜品: {dish} | 图片: {img_path} | MOCK={int(MOCK)}")
    result = inspect_dish(img_path, dish)
    print(f"质检结果: {result}")
    print(
        f"{'✅ 合格' if result['pass'] else '🚨 不合格'} "
        f"| 得分: {result['score']} | {result['reason']}"
    )
