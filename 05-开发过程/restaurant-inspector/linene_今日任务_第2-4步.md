# linene 今日任务：第 2-4 步（建表 + 质检 Agent + 编排状态机）

## 大前提：在服务器上跑，连真模型

第 2、3 步的代码你本机 mock 已经跑通了。今天的目标是**在服务器上用真 Omni 跑通，并补上第 4 步**。

工作位置：SSH 进服务器后，在 **`~/Test/linene/`** 你自己的文件夹里搞，跟队长互不干扰。

```bash
ssh -p <端口> <用户名>@<服务器地址>      # 密码另行获取（不在仓库中保存）
cd ~/Test/linene/
```

把 `dish_inspection_db.py`、`dish_inspector.py`、`test.jpg` 传到这个文件夹里（或用 git 拉）。

---

## 接口约定（★三人共用，别改名字）

质检函数最终长这样，第 4 步状态机和第 6 步前端都按这个调用：

```python
def inspect_dish(image_path: str, dish_name: str) -> dict:
    # 返回 {"score": float, "pass": bool, "reason": str}
    ...
```

已定案：函数名就叫 **`inspect_dish`**，返回 `{score, pass, reason}`，不要改。

---

## 第 2 步：SQLite 建表（已完成，确认即可）

`dish_inspection_db.py` 已经写好了两张表：

- **dishes**（菜品考核标准）：name / standard / cost，预置了东坡肉、砂锅大闸蟹
- **records**（出菜记录）：timestamp / dish_name / score / passed / reason / cost

跑一次初始化并验证：

```bash
python3 dish_inspection_db.py
```

看到"数据库初始化完成"和两条菜品标准就 OK，会生成 `restaurant.db`。

---

## 第 3 步：质检 Agent 切真模型（今天的重点）

代码 `dish_inspector.py` 逻辑已完整（读图 → 512×512 → base64 → 取标准 → 拼 prompt → 调 Omni → JSON 解析兜底）。连接地址已改成默认 `localhost:30700`，在服务器里跑不用改。

**关键：关掉 mock 开关，切真模型。** 默认 `MOCK=1` 走假数据，测真模型要：

```bash
export MOCK=0
python3 dish_inspector.py test.jpg 东坡肉
```

正常应该打印出 Omni 真实给的 `{score, pass, reason}`。

### 真模型测试重点验证三件事（mock 验不出来的）

1. **Omni 能不能看清压到 512×512 的图** —— 描述对不对得上图片内容
2. **严格 prompt 能不能逼它只吐 JSON** —— 有没有夹带"好的，评分如下…"这种废话
3. **JSON 解析容错生不生效** —— 如果模型夹废话，`_parse_json_result` 能不能正常抠出 JSON

如果模型总爱多说话导致解析不稳，就回来调 prompt（把"不要输出任何其他文字"写得更狠，或加"直接以 { 开头"）。这步大概率要反复调几次，正常。

---

## 第 4 步：编排状态机 + 入库（今天新增）

这步是**纯 Python if/else，不用大模型**。作用是出菜口的分流员：拿到质检分数，合格的放行进销售、不合格的拦截进损耗 + 弹警报，并把结果写进 records 表。

新建 `orchestrator.py`，实现一个函数，逻辑如下：

```python
import sqlite3
from datetime import datetime
from dish_inspector import inspect_dish

DB_PATH = "restaurant.db"
PASS_LINE = 8.0   # 8 分及以上放行

def _get_cost(dish_name: str) -> float:
    conn = sqlite3.connect(DB_PATH)
    row = conn.execute("SELECT cost FROM dishes WHERE name=?", (dish_name,)).fetchone()
    conn.close()
    return row[0] if row else 0.0

def process_dish(image_path: str, dish_name: str) -> dict:
    """质检 + 分流 + 入库。返回带 action 字段的完整结果。"""
    result = inspect_dish(image_path, dish_name)       # 调质检 Agent
    cost = _get_cost(dish_name)
    passed = result["score"] >= PASS_LINE              # 确定性判定，别用模型的 pass

    # 入库：一次出菜写一条
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        "INSERT INTO records (timestamp, dish_name, score, passed, reason, cost) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (datetime.now().strftime("%H:%M"), dish_name, result["score"],
         int(passed), result["reason"], cost),
    )
    conn.commit()
    conn.close()

    # 分流
    if passed:
        action = "放行上桌，计入销售"
    else:
        action = f"拦截，计入损耗账本（损失 {cost} 元），拉红色警报"

    return {**result, "passed": passed, "cost": cost, "action": action}
```

### 第 4 步的两个要点

1. **放行线用代码判，不用模型的 `pass` 字段。** 用 `score >= 8.0` 自己算 `passed`，因为"8 分放行"这条规则必须每次一模一样，不能让模型的随机性搅乱演示。
2. **一次出菜写一条 records。** 合格不合格都写，损耗金额 = 不合格菜的 cost，报告那头（第 5 步）全靠这张表聚合。

测试：

```bash
export MOCK=0
python3 -c "from orchestrator import process_dish; print(process_dish('test.jpg', '东坡肉'))"
```

跑完去查一下 records 表有没有写进去：

```bash
python3 -c "import sqlite3; [print(r) for r in sqlite3.connect('restaurant.db').execute('SELECT * FROM records')]"
```

---

## 今日验收标准

- [ ] `dish_inspection_db.py` 跑通，restaurant.db 生成，两条菜品标准在
- [ ] `MOCK=0` 下 `dish_inspector.py` 连真 Omni 返回真实 JSON，图看得对、能稳定吐 JSON
- [ ] `orchestrator.py` 写好，`process_dish()` 能质检 + 分流 + 写 records 表
- [ ] 合格菜（≥8分）走"放行"、不合格菜（<8分）走"拦截+损耗"，records 里能查到记录

## 依赖（服务器上装，都加 --break-system-packages）

```bash
pip install openai opencv-python-headless --break-system-packages
```

（服务器上用 `opencv-python-headless`，不是 `opencv-python`，因为没图形界面）

## 有问题问队长

- prompt 调不稳、模型老夹废话 → 反馈队长一起调
- 连不上模型 → 先 `curl http://localhost:30700/v1/models` 看服务活没活
