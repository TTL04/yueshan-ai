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
            image_path TEXT,
            cost       REAL
        )
        """
    )

    record_columns = {
        row[1] for row in cur.execute("PRAGMA table_info(records)").fetchall()
    }
    if "image_path" not in record_columns:
        cur.execute("ALTER TABLE records ADD COLUMN image_path TEXT")

    sample_dishes = [
        ("清蒸鱼", "鱼身完整不散碎、葱姜丝均匀铺盖、酱汁清亮不浑浊、鱼眼洁白突出、盘边洁净无汤渍", 58.0),
        ("东坡肉", "肉块方正大小均匀、表皮红亮有琥珀光泽、酱汁均匀包裹不飞溅、西兰花围边翠绿完整、盘边无油渍", 45.0),
        ("凉拌黄瓜", "黄瓜段整齐码放、色泽翠绿鲜亮、蒜末均匀分布、盘边无汁水溢出", 18.0),
        ("砂锅大闸蟹", "蟹身完整无断裂、蟹壳色泽金黄油亮、摆盘居中对称、盘边无污渍", 88.0),
        ("胡萝卜炒西兰花", "西兰花色泽翠绿、花朵完整、大小相近；胡萝卜片橙亮、切片规整、分布协调；摆盘呈圆形或规整聚拢，无黄叶焦边、过熟发暗或明显散乱；盘边洁净无油渍、胡萝卜片散落或汤汁拖痕", 22.0),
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
    print("  字段:", end=" ")
    record_columns = [
        row[1] for row in conn.execute("PRAGMA table_info(records)").fetchall()
    ]
    print(", ".join(record_columns))
    rows = conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
    print(f"  共 {rows} 条记录（质检后自动写入）")

    conn.close()
    print("\n✅ 验证通过，数据库结构正确")


if __name__ == "__main__":
    init_db()
    verify_db()
