# linene 任务说明：第5步（前两块）—— 数据聚合 + Nemotron 写日报

> 这两块**不依赖你之前写的 orchestrator**，只依赖已经定好的 `records` 表结构和已经起好的 Nemotron 服务，现在就能写。
> 第5步总共三块，这份只包含前两块。第三块（Omni + StepFun 改进事项卡）由队长负责。

---

## 背景：第5步是"闭店经营日报"

老板闭店时点一下"生成今日经营报告"，一键跑完。整个第5步产出三块东西：

1. **聚合当天数据**（纯代码，本文件负责）→ 产出一个汇总字典
2. **Nemotron 写日报文字**（本文件负责）→ 三段式日报
3. Omni + StepFun 改进事项卡（队长负责，不用你管）

你这两块的产物会喂给第6步前端 Tab2 展示。

---

## 第一块：数据聚合脚本 `report_aggregator.py`

### 要干什么
从 `records` 表把**今天**所有出菜记录捞出来，用纯 SQL/Python 算成汇总数字，打包成一个字典。**不用大模型**，纯确定性计算——数字必须每次一模一样。

### 接口约定（队长会按这个字典结构写第三块和前端，字段名不要改）

```python
def aggregate_today(db_path: str = "restaurant.db") -> dict:
    """聚合今天的经营数据，返回汇总字典。"""
    return {
        "date": "2026-07-17",          # 今天日期
        "total_dishes": 20,            # 今日总出菜数
        "pass_count": 16,              # 合格数
        "fail_count": 4,               # 不合格（被拦截）数
        "avg_score": 8.2,             # 全场平均品控分
        "dish_stats": [                # 各菜统计
            {"name": "东坡肉", "count": 10, "pass": 8, "avg_score": 7.9},
            {"name": "砂锅大闸蟹", "count": 10, "pass": 8, "avg_score": 8.5},
        ],
        "intercepts": [                # 被拦截明细（第三块 Omni 看图要用）
            {"timestamp": "19:30", "dish_name": "东坡肉",
             "score": 6.8, "reason": "盘边有油渍",
             "image_path": "/path/to/img.jpg"},
        ],
        "waste_amount": 180.0,         # 损耗金额（不合格菜的 cost 之和）
    }
```

### 计算规则
- **今天**：用 `WHERE date(timestamp) = date('now', 'localtime')` 过滤，或按你 timestamp 存的格式来筛
- **total_dishes**：今天 records 总条数
- **pass_count / fail_count**：`passed=1` 和 `passed=0` 各多少条
- **avg_score**：所有记录 score 的平均
- **dish_stats**：按 `dish_name` 分组，算每道菜的出菜数、合格数、平均分
- **intercepts**：所有 `passed=0` 的记录，带上 `image_path`（第三块 Omni 要回头看这些不合格菜的原图）
- **waste_amount**：所有 `passed=0` 记录的 `cost` 之和

### ⚠️ 前置依赖
`intercepts` 里要带 `image_path`，这依赖你在第4步 orchestrator 入库时把图片路径存进 records 表。如果 records 表还没加 `image_path` 字段，先加上（第4步任务说明里已经提过）。

### 验收
先手动往 records 表插几条测试数据（合格/不合格都有），跑 `aggregate_today()`，打印出来的字典字段齐、数字对，就算通过。

---

## 第二块：Nemotron 写日报 `report_writer.py`

### 要干什么
把上面的汇总字典喂给 **Nemotron-9B**（已起好的第二个服务），让它写成三段式经营日报：今日销售战报、品控质量看板、经营管理建议。

### 关键原则：数字代码填，模型只写点评
关键数字（出菜数、合格率、损耗金额）**在代码里用真值填进模板**，模型只负责写自然语言的点评和建议。**绝不能让模型自己报数字**，否则它会瞎编、改数。做法是：prompt 里把真实数字告诉它，明确要求"基于以下数据写点评，不要修改任何数字"。

### 连接方式（跟 Omni 不同的端口）

```python
import os
from openai import OpenAI

NEMOTRON_URL = os.getenv("NEMOTRON_URL", "http://localhost:30701/v1")
client = OpenAI(base_url=NEMOTRON_URL, api_key="dummy")

resp = client.chat.completions.create(
    model="nemotron",              # 注意模型名是 nemotron，不是 omni
    messages=[{"role": "user", "content": prompt}],
    temperature=0.7,               # 写作类可以高一点，让文字自然
    max_tokens=800,
)
text = resp.choices[0].message.content
```

> 注意：Nemotron 是**纯文本**模型，只传文字 prompt，**不传图片**。跟 Omni 的多模态调用不一样。

### 接口约定

```python
def write_daily_report(summary: dict) -> str:
    """把聚合字典写成三段式经营日报文字。"""
    ...
    return report_text
```

### prompt 参考思路
把汇总字典格式化成一段清晰的数据文本塞进 prompt，例如：

```
你是一位资深餐饮经营顾问。请根据以下今日经营数据，写一份三段式经营日报。

【今日数据】
- 总出菜数：20 份
- 合格：16 份，不合格：4 份，合格率 80%
- 全场平均品控分：8.2
- 损耗金额：180 元
- 各菜表现：东坡肉 10份/合格8份/均分7.9；砂锅大闸蟹 10份/合格8份/均分8.5
- 被拦截情况：东坡肉 19:30 盘边有油渍(6.8分)

请写成三段：
1. 今日销售战报
2. 品控质量看板
3. 经营管理建议

要求：基于以上数据写点评和建议，不要修改或编造任何数字，语言专业简洁。
```

### 验收
先用一个**假的汇总字典**（手写几个数字）测通，看 Nemotron 写出来的中文日报：三段齐不齐、数字有没有被改、语言通不通顺。这一步顺便验证 9B 的中文写作水平够不够用。写得好 = 这块完成。

---

## 今日验收清单（第5步前两块）

- [ ] records 表已加 `image_path` 字段（第4步顺带）
- [ ] `aggregate_today()` 跑通，字典字段齐、数字正确
- [ ] `write_daily_report()` 用假字典跑通，Nemotron 写出通顺的三段式日报，数字没被改
- [ ] 两个函数各自独立可跑（`report_aggregator.py` 和 `report_writer.py`）

---

## 接口清单（供联调对齐）

| 函数 | 位置 | 输入 | 输出 |
|------|------|------|------|
| `aggregate_today(db_path)` | report_aggregator.py | 数据库路径 | 汇总字典（见上面结构） |
| `write_daily_report(summary)` | report_writer.py | 汇总字典 | 日报文字 str |

> 汇总字典的字段结构是队长写第三块（Omni 改进卡）和第6步前端的依据，**字段名请保持一致**，要改先跟队长说。
