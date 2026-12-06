import json
import re
import sqlite3
from datetime import datetime


def _round_score(value):
    return round(float(value or 0.0), 2)


def _matches_date(conn, timestamp: str, target_date: str) -> bool:
    if not timestamp:
        return False

    if re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", timestamp):
        return target_date == datetime.now().strftime("%Y-%m-%d")

    parsed_date = conn.execute("SELECT date(?)", (timestamp,)).fetchone()[0]
    return parsed_date == target_date


def aggregate_date(target_date=None, db_path: str = "restaurant.db") -> dict:
    selected_date = target_date or datetime.now().date()
    date_text = selected_date.strftime("%Y-%m-%d")
    summary = {
        "date": date_text,
        "total_dishes": 0,
        "pass_count": 0,
        "fail_count": 0,
        "avg_score": 0.0,
        "dish_stats": [],
        "intercepts": [],
        "waste_amount": 0.0,
    }

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    rows = conn.execute(
        """
        SELECT timestamp, dish_name, score, passed, reason, image_path, cost
        FROM records
        ORDER BY id
        """
    ).fetchall()

    selected_rows = [
        row for row in rows if _matches_date(conn, row["timestamp"], date_text)
    ]

    if not selected_rows:
        conn.close()
        return summary

    total_score = 0.0
    dish_map = {}

    for row in selected_rows:
        dish_name = row["dish_name"]
        score = float(row["score"] or 0.0)
        passed = int(row["passed"] or 0)
        cost = float(row["cost"] or 0.0)

        summary["total_dishes"] += 1
        summary["pass_count"] += 1 if passed == 1 else 0
        summary["fail_count"] += 1 if passed == 0 else 0
        total_score += score

        if dish_name not in dish_map:
            dish_map[dish_name] = {
                "name": dish_name,
                "count": 0,
                "pass": 0,
                "score_total": 0.0,
            }
        dish_map[dish_name]["count"] += 1
        dish_map[dish_name]["pass"] += 1 if passed == 1 else 0
        dish_map[dish_name]["score_total"] += score

        if passed == 0:
            summary["intercepts"].append(
                {
                    "timestamp": row["timestamp"],
                    "dish_name": dish_name,
                    "score": score,
                    "reason": row["reason"] or "",
                    "image_path": row["image_path"] or "",
                }
            )
            summary["waste_amount"] += cost

    summary["avg_score"] = _round_score(total_score / summary["total_dishes"])
    summary["waste_amount"] = round(summary["waste_amount"], 2)
    summary["dish_stats"] = [
        {
            "name": item["name"],
            "count": item["count"],
            "pass": item["pass"],
            "avg_score": _round_score(item["score_total"] / item["count"]),
        }
        for item in dish_map.values()
    ]

    conn.close()
    return summary


def aggregate_today(db_path: str = "restaurant.db") -> dict:
    return aggregate_date(db_path=db_path)


if __name__ == "__main__":
    print(json.dumps(aggregate_today(), ensure_ascii=False, indent=2))
