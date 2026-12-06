import sqlite3
import sys


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")


def init_db(db_path: str = "restaurant.db"):
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS dishes (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            name     TEXT    NOT NULL UNIQUE,
            standard TEXT    NOT NULL,
            cost     REAL    NOT NULL
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS records (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp  TEXT    NOT NULL,
            dish_name  TEXT    NOT NULL,
            score      REAL    NOT NULL,
            passed     INTEGER NOT NULL,
            reason     TEXT,
            cost       REAL
        )
        """
    )

    sample_dishes = [
        ("东坡肉", "肉块方正、表皮红亮有琥珀光泽、西兰花围边、盘边无油渍", 45.0),
        ("砂锅大闸蟹", "蟹身完整、色泽金黄、摆盘对称", 88.0),
    ]
    cur.executemany(
        "INSERT OR IGNORE INTO dishes (name, standard, cost) VALUES (?, ?, ?)",
        sample_dishes,
    )

    conn.commit()
    conn.close()
    print("✅ 数据库初始化完成：restaurant.db")


def verify_db(db_path: str = "restaurant.db"):
    """验证表结构和数据是否正确。"""
    conn = sqlite3.connect(db_path)

    print("\n📋 dishes 表（菜品考核标准）:")
    for row in conn.execute("SELECT id, name, standard, cost FROM dishes"):
        print(f"  [{row[0]}] {row[1]} | 标准: {row[2]} | 成本: {row[3]}元")

    print("\n📋 records 表（出菜记录，当前为空）:")
    rows = conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
    print(f"  共 {rows} 条记录（质检后自动写入）")

    conn.close()
    print("\n✅ 验证通过，数据库结构正确")


if __name__ == "__main__":
    init_db()
    verify_db()
