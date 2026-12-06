import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from dish_inspector import inspect_dish


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "restaurant.db"
PASS_LINE = 8.0


def _get_cost(dish_name: str) -> float:
    conn = sqlite3.connect(DB_PATH)
    row = conn.execute(
        "SELECT cost FROM dishes WHERE name=?",
        (dish_name,),
    ).fetchone()
    conn.close()

    return float(row[0]) if row else 0.0


def process_dish(image_path: str, dish_name: str = None, business_date=None, candidates: list[str] = None) -> dict:
    """质检 + 分流 + 入库。
    若传入 candidates 则使用一体化识别+质检；否则使用 dish_name 走原有流程。"""
    if candidates:
        from dish_inspector import inspect_with_identification

        result = inspect_with_identification(image_path, candidates)
        dish_name = result["dish_name"]
    else:
        result = inspect_dish(image_path, dish_name)
    score = float(result["score"])
    reason = result.get("reason", "")
    cost = _get_cost(dish_name)
    parse_error = bool(result.get("parse_error"))
    record_cost = 0.0 if parse_error else cost
    passed = False if parse_error else bool(result.get("pass", score >= PASS_LINE))

    record_date = business_date or datetime.now().date()
    timestamp = datetime.combine(record_date, datetime.now().time()).strftime(
        "%Y-%m-%d %H:%M:%S"
    )

    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        "INSERT INTO records "
        "(timestamp, dish_name, score, passed, reason, image_path, cost) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            timestamp,
            dish_name,
            score,
            int(passed),
            reason,
            image_path,
            record_cost,
        ),
    )
    conn.commit()
    conn.close()

    if parse_error:
        action = "模型返回格式异常，未计入损耗，请重新质检"
    elif passed and result.get("needs_adjustment"):
        action = f"调整后放行，不计损耗。服务员出餐前：{result.get('adjustment', '完成轻微整改')}"
    elif passed:
        action = "放行上桌，计入销售"
    else:
        action = f"拦截，计入损耗账本（损失 {cost} 元），拉红色警报"

    return {
        **result,
        "score": score,
        "pass": passed,
        "reason": reason,
        "image_path": image_path,
        "passed": passed,
        "parse_error": parse_error,
        "cost": record_cost,
        "action": action,
    }


if __name__ == "__main__":
    img_path = sys.argv[1] if len(sys.argv) > 1 else "test.jpg"
    dish = sys.argv[2] if len(sys.argv) > 2 else "东坡肉"
    print(f"编排开始 | 菜品: {dish} | 图片: {img_path} | MOCK={os.getenv('MOCK', '1')}")

    res = process_dish(img_path, dish)

    print(f"[1] 质检得分: {res['score']} | 合格: {res['passed']} | 评语: {res['reason']}")
    print(f"[2] 判定动作: {res['action']}")
    print(f"[3] 已入库 records | image_path={res['image_path']} | cost={res['cost']}")
