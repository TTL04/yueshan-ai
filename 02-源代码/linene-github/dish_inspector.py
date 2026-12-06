import base64
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

import cv2
from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")


MOCK = os.getenv("MOCK", "1") == "1"
BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "restaurant.db"
REFERENCE_DIR = BASE_DIR / "菜品质检照片" / "菜品JPG"
OMNI_URL = os.getenv("OMNI_URL", "http://localhost:30700/v1")
OMNI_MODEL = os.getenv("OMNI_MODEL", "omni")

SCORE_WEIGHTS = {
    "main": 0.30,
    "side": 0.20,
    "garnish": 0.10,
    "sauce": 0.15,
    "plating": 0.15,
    "cleanliness": 0.10,
}
SCORE_LABELS = {
    "main": "主体",
    "side": "配菜/围边",
    "garnish": "小料",
    "sauce": "汤汁/酱汁",
    "plating": "摆盘",
    "cleanliness": "清洁",
}

REQUIRED_DIMENSIONS_BY_DISH = {
    "东坡肉": {"main", "side", "garnish", "sauce", "plating", "cleanliness"},
    "砂锅大闸蟹": {"main", "side", "garnish", "sauce", "plating", "cleanliness"},
    "清蒸鱼": {"main", "garnish", "sauce", "plating", "cleanliness"},
    "凉拌黄瓜": {"main", "garnish", "sauce", "plating", "cleanliness"},
}
GLOBAL_REQUIRED_DIMENSIONS = {"main", "plating", "cleanliness"}

REFERENCE_IMAGE_BY_DISH = {
    "东坡肉": REFERENCE_DIR / "dongpo_good.jpg",
    "砂锅大闸蟹": REFERENCE_DIR / "crab_good.jpg",
    "清蒸鱼": REFERENCE_DIR / "steamed_fish_good.jpg",
    "凉拌黄瓜": REFERENCE_DIR / "cucumber_good.jpg",
    "胡萝卜炒西兰花": REFERENCE_DIR / "broccoli_good.jpg",
}

def _reference_path_for_dish(dish_name: str) -> Path | None:
    reference_path = REFERENCE_IMAGE_BY_DISH.get(dish_name)
    if reference_path and reference_path.exists():
        return reference_path

    for suffix in (".jpg", ".jpeg", ".png", ".webp"):
        candidate = REFERENCE_DIR / f"{dish_name}{suffix}"
        if candidate.exists():
            return candidate
    return None

DISH_SPECIFIC_GUIDANCE = {
    "东坡肉": (
        "识别时红亮方形肉块是主体，西兰花只是围边或配菜；只要画面中有明显东坡肉/红烧肉块，"
        "即使同时出现西兰花，也应按东坡肉质检。东坡肉必须逐项检查：1肉块，2西兰花围边，3葱花小料，"
        "4酱汁，5盘边清洁。西兰花围边不是可忽略装饰，必须确认是否存在、是否围绕肉块摆放、"
        "是否翠绿完整、数量是否明显不足、是否发黄或散乱；缺失或明显散乱应扣分，严重时低于8分。"
        "肉块应方正厚实、大小均匀、表皮红亮有琥珀光泽；葱花应在肉块上方且不过度散落；"
        "酱汁应红亮均匀包裹肉块但不飞溅；盘边必须洁净无油渍、酱汁拖痕、残渣。"
    ),
    "砂锅大闸蟹": (
        "本菜通常呈现为砂锅内两只整蟹配香菇、笋片、葱段和汤汁，但质检重点不是机械数螃蟹只数，"
        "而是看蟹身是否完整、蟹壳是否金黄油亮、蟹脚是否属于整蟹自然连接。"
        "蟹脚交叠和蟹身被配菜轻微遮挡可以接受，但不能把贯穿蟹壳的明显裂口解释成自然纹理。"
        "出现明显多余散落蟹脚、断脚残肢、贯穿性裂壳、"
        "蟹壳破碎散落、蟹身残缺、色泽灰暗发黑、摆放凌乱时才应按主体问题明显扣分。"
        "必须观察待检图最外圈浅色锅沿，褐色斑点、成片汤渍和挂壁都属于脏污，不能当成锅体花纹。"
        "锅沿、砂锅内沿和可见容器边缘必须洁净；如果有明显油渍、汤汁飞溅、"
        "酱汁挂壁或脏污，即使蟹本身完整，也必须低于8分并判定拦截。"
        "香菇、笋片、葱段等小料必须以待检图中实际可见为准，禁止因文字标准而假定存在；"
        "葱段缺失、焦黑或散乱应扣分。裂壳、锅沿明显脏污均属于硬性拦截。"
    ),
    "清蒸鱼": (
        "本菜标准图中鱼身周围和盘内凹槽有正常酱汁池，这是清蒸鱼合格呈现，"
        "不能把盘内酱汁误判为盘边汤渍。盘边洁净只看白色外沿、可见盘沿和桌面，"
        "若外沿有明显汤汁飞溅、残渣、油渍，或鱼身明显破碎、葱姜丝散乱，"
        "才应明显扣分并低于8分。葱丝、姜丝或绿色葱段属于关键小料，应铺在鱼身中部且分布整齐；"
        "小料严重缺失、堆成一团、明显干枯发黑或偏离鱼身，应按标准扣分。"
    ),
    "凉拌黄瓜": (
        "黄瓜是主体，应为段状或片状且码放整齐，主体黄瓜应集中在盘心或标准摆盘区域内。"
        "必须按待检图实际形态评分，不能照抄文字标准并声称其呈规则方形。"
        "若有黄瓜条明显脱离主体队列、斜插散落、掉到盘外或落在可见桌面上，应判定摆盘不合格，"
        "即使黄瓜本身新鲜也必须低于8分并拦截。色泽应翠绿鲜亮，不能发蔫发黄。"
        "蒜末、辣椒圈、酱汁等小料需要落在主体黄瓜上且分布均匀，不能明显集中成团、散落到盘边或桌面。"
        "盘边和可见桌面必须洁净；汁水外溢、盘边有酱汁拖痕、油点、残渣或小料散点，应明显扣分，严重时拦截。"
    ),
    "胡萝卜炒西兰花": (
        "如果画面里主体是西兰花花球/小朵蔬菜，并搭配胡萝卜片或橙色胡萝卜配菜，应按胡萝卜炒西兰花识别；"
        "如果西兰花旁边同时有明显红亮肉块，应优先识别为东坡肉，因为西兰花可能只是东坡肉围边。"
        "质检时西兰花应翠绿、花朵完整、大小相近，胡萝卜片应橙亮、切片规整、分布协调；"
        "整体摆盘应圆形或规整聚拢，不能散乱、发黄、焦边或过熟发暗。"
        "盘边和可见桌面必须洁净；如果胡萝卜片、西兰花、小料或酱汁明显掉到盘外/桌面，"
        "或有大面积酱汁外溢、油点、残渣污染，应低于8分并拦截。"
    ),
}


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


def _load_candidate_standards(candidates: list[str]) -> list[tuple[str, str]]:
    if not candidates:
        return []

    placeholders = ",".join("?" for _ in candidates)
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute(
        f"SELECT name, standard FROM dishes WHERE name IN ({placeholders})",
        candidates,
    ).fetchall()
    conn.close()

    standards = {name: standard for name, standard in rows}
    return [(name, standards.get(name, "")) for name in candidates]


def _identity_rule_for_dish(dish_name: str) -> str:
    rules = {
        "东坡肉": "红亮方形肉块/红烧肉块为主体，可有西兰花围边和葱花；只有西兰花不能判东坡肉",
        "砂锅大闸蟹": "必须能看到螃蟹主体、蟹壳、蟹身或蟹脚结构；没有蟹类结构绝不能判大闸蟹",
        "清蒸鱼": "完整鱼身或明显鱼头鱼尾鱼身结构为主体，常有葱姜丝和酱汁",
        "凉拌黄瓜": "黄瓜段、黄瓜条或黄瓜片为主体，常有蒜末、辣椒和凉拌酱汁",
        "胡萝卜炒西兰花": "西兰花花球/小朵蔬菜为主体，搭配橙色胡萝卜片；没有红亮肉块时应选本菜",
    }
    return rules.get(dish_name, "按菜名对应的主体食材判断")


def _encode_image(image_path: str | Path) -> str:
    img = cv2.imread(str(image_path))
    if img is None:
        raise ValueError(f"图片读取失败: {image_path}")

    img = cv2.resize(img, (512, 512))
    _, buf = cv2.imencode(".jpg", img)
    return base64.b64encode(buf).decode()


def _image_message_part(image_path: str | Path) -> dict:
    return {
        "type": "image_url",
        "image_url": {"url": f"data:image/jpeg;base64,{_encode_image(image_path)}"},
    }


def _chat_completion(client, messages, max_tokens: int, json_mode: bool = False):
    kwargs = {
        "model": OMNI_MODEL,
        "messages": messages,
        "temperature": 0,
        "max_tokens": max_tokens,
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    try:
        return client.chat.completions.create(**kwargs)
    except Exception:
        if not json_mode:
            raise
        kwargs.pop("response_format", None)
        return client.chat.completions.create(**kwargs)


def _normalize_dimension_scores(raw_scores) -> dict:
    scores = {}
    raw_scores = raw_scores if isinstance(raw_scores, dict) else {}
    for key in SCORE_WEIGHTS:
        item = raw_scores.get(key, {})
        if isinstance(item, dict):
            value = item.get("score", 0)
            reason = str(item.get("reason", "")).strip()
            applicable = item.get("applicable")
        else:
            value = item
            reason = ""
            applicable = None
        try:
            score = float(value)
        except (TypeError, ValueError):
            score = 0.0
        # An absent category must not contribute a free 10 points or a punitive 0.
        stated_not_applicable = bool(
            re.search(r"(?:^|[，。；\s])(?:无|没有|无需)(?:配菜|围边|小料|酱汁|汤汁)|不适用", reason)
        )
        if stated_not_applicable:
            applicable = False
        elif applicable is None:
            applicable = True
        scores[key] = {
            "score": max(0.0, min(10.0, round(score, 2))),
            "reason": reason,
            "applicable": bool(applicable),
        }
    return scores


def _weighted_score(dimension_scores: dict) -> float:
    applicable = [
        key
        for key in SCORE_WEIGHTS
        if dimension_scores.get(key, {}).get("applicable", True)
    ]
    weight_total = sum(SCORE_WEIGHTS[key] for key in applicable)
    if not weight_total:
        return 0.0
    total = sum(
        dimension_scores[key]["score"] * SCORE_WEIGHTS[key]
        for key in applicable
    )
    return round(total / weight_total, 2)


def _fallback_dimension_reason(key: str, reason: str) -> str:
    reason_text = str(reason).strip()
    if reason_text and reason_text not in ("符合文字标准，判定放行", "模型未返回JSON，但分析显示符合标准，判定放行"):
        if key == "cleanliness" and any(marker in reason_text for marker in ("盘边", "锅沿", "桌面", "脏污", "污染", "洁净", "油渍", "残渣")):
            return reason_text
        if key == "plating" and any(marker in reason_text for marker in ("摆盘", "散乱", "脱离", "不规整", "掉到盘外")):
            return reason_text
        if key == "sauce" and any(marker in reason_text for marker in ("酱汁", "汤汁", "外溢", "飞溅")):
            return reason_text
        if key == "side" and any(marker in reason_text for marker in ("配菜", "围边", "西兰花", "胡萝卜", "香菇", "笋片")):
            return reason_text
    defaults = {
        "main": "主体按总评估算",
        "side": "配菜围边按总评估算",
        "garnish": "小料按总评估算",
        "sauce": "汤汁酱汁按总评估算",
        "plating": "摆盘按总评估算",
        "cleanliness": "清洁按总评估算",
    }
    return defaults[key]


def _fallback_dimension_scores(score: float, reason: str) -> dict:
    try:
        base = float(score)
    except (TypeError, ValueError):
        base = 0.0
    return {
        key: {
            "score": max(0.0, min(10.0, round(base, 2))),
            "reason": _fallback_dimension_reason(key, reason),
            "applicable": True,
        }
        for key in SCORE_WEIGHTS
    }


def _normalize_inspection_json(data: dict) -> dict:
    if "dimension_scores" in data and isinstance(data["dimension_scores"], dict):
        dimension_scores = _normalize_dimension_scores(data["dimension_scores"])
        score = _weighted_score(dimension_scores)
    else:
        score = float(data.get("score", 0.0))
        dimension_scores = _fallback_dimension_scores(score, str(data.get("reason", "")))
    return {
        **data,
        "score": max(0.0, min(10.0, round(score, 2))),
        "pass": bool(data.get("pass", score >= 8.0)),
        "reason": str(data.get("reason", "")).replace("溅溅", "飞溅"),
        "dimension_scores": dimension_scores,
        "hard_fail": bool(data.get("hard_fail", False)),
    }


def _enforce_required_dimensions(result: dict, dish_name: str) -> dict:
    scores = result.get("dimension_scores") or {}
    required = GLOBAL_REQUIRED_DIMENSIONS | REQUIRED_DIMENSIONS_BY_DISH.get(dish_name, set())
    for key in required:
        if key in scores:
            scores[key]["applicable"] = True
    if scores:
        result["dimension_scores"] = scores
        result["score"] = _weighted_score(scores)
    return result


def _has_real_dimension_scores(result: dict) -> bool:
    scores = result.get("dimension_scores")
    if not isinstance(scores, dict):
        return False
    return any(
        isinstance(item, dict) and "按总评估算" not in str(item.get("reason", ""))
        for item in scores.values()
    )


def _parse_json_result(raw: str) -> dict:
    def _valid_result(data) -> bool:
        if not isinstance(data, dict):
            return False
        if not isinstance(data.get("pass"), bool) or not isinstance(data.get("reason"), str):
            return False
        if isinstance(data.get("dimension_scores"), dict):
            return True
        if "score" in data:
            try:
                float(data["score"])
                return True
            except (TypeError, ValueError):
                return False
        return False

    cleaned_raw = raw.strip()
    if "</think>" in cleaned_raw:
        cleaned_raw = cleaned_raw.split("</think>")[-1].strip()
    cleaned_raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned_raw, flags=re.IGNORECASE).strip()

    try:
        data = json.loads(cleaned_raw)
        if _valid_result(data):
            return _normalize_inspection_json(data)
    except Exception:
        decoder = json.JSONDecoder()
        for idx, char in enumerate(cleaned_raw):
            if char != "{":
                continue
            try:
                data, _ = decoder.raw_decode(cleaned_raw[idx:])
                if _valid_result(data):
                    return _normalize_inspection_json(data)
            except Exception:
                continue
        matches = re.findall(r"\{[^{}]*\}", cleaned_raw, re.DOTALL)
        for json_text in reversed(matches):
            try:
                data = json.loads(json_text)
                if _valid_result(data):
                    return _normalize_inspection_json(data)
            except Exception:
                continue
    return {
        "score": 0,
        "pass": False,
        "reason": "解析失败：模型未返回有效质检 JSON",
        "parse_error": True,
    }


def _parse_inspection_result(raw: str) -> dict:
    result = _parse_json_result(raw)
    if not str(result.get("reason", "")).startswith("解析失败"):
        result["reason"] = result["reason"].replace("溅溅", "飞溅")
        return result

    answer_text = raw.split("</think>")[-1].strip() if "</think>" in raw else raw
    score_match = re.search(r"(?:最终分数|质检分数|评分|给分)[\"'`*：:\s]*(\d+(?:\.\d+)?)", answer_text, re.IGNORECASE)
    if not score_match:
        score_match = re.search(r"(?:最终分数|质检分数|评分|给分)[^\d]{0,24}(\d+(?:\.\d+)?)\s*/\s*10", answer_text, re.IGNORECASE)
    if not score_match:
        score_match = re.search(r"(?:score is|score:|score：)[^\d]{0,24}(\d+(?:\.\d+)?)", answer_text, re.IGNORECASE)
    if not score_match:
        score_match = re.search(r"Score:\s*(\d+(?:\.\d+)?)", answer_text, re.IGNORECASE)

    pass_match = re.search(r"(?:pass|通过与否|是否通过)[\"'`*：:\s]*(true|false)", answer_text, re.IGNORECASE)

    score = float(score_match.group(1)) if score_match else 0.0
    passed = pass_match.group(1).lower() == "true" if pass_match else score >= 8.0
    chinese_sentences = [
        re.sub(r"^[^\u4e00-\u9fff]+", "", sentence).strip(" 。；;：:")
        for sentence in re.findall(r"[\u4e00-\u9fff][\u4e00-\u9fff，、；：：“”《》（）0-9A-Za-z\s]{8,90}[。；]", raw)
    ]
    chinese_reason = ""
    for sentence in reversed(chinese_sentences):
        if any(keyword in sentence for keyword in ("蟹", "锅沿", "砂锅", "油渍", "脏污", "洁净", "放行", "拦截", "标准")):
            chinese_reason = sentence
            break
    cleaned = raw.split("</think>")[-1] if "</think>" in raw else raw
    if cleaned == raw:
        final_json = re.search(
            r"\{[^{}]*[\"']score[\"']\s*:\s*\d+(?:\.\d+)?[^{}]*[\"']pass[\"']\s*:\s*(?:true|false)[^{}]*[\"']reason[\"'][^{}]*\}",
            raw,
            re.IGNORECASE | re.DOTALL,
        )
        if final_json:
            cleaned = final_json.group(0)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > 180:
        cleaned = cleaned[:180].rstrip() + "..."
    looks_like_prompt_echo = any(
        marker in cleaned
        for marker in (
            "The user wants",
            "Analyze the Criteria",
            "Analyze the Request",
            "Qualified Reference Image",
            "Pending Inspection Image",
            "Task:",
            "Role:",
        )
    )
    looks_like_english_analysis = bool(re.search(r"[A-Za-z]{4,}", cleaned)) and any(
        marker in cleaned.lower()
        for marker in (
            "evaluate",
            "standards",
            "image",
            "score",
            "pass",
            "fail",
            "clean",
            "stain",
            "splash",
        )
    )
    if looks_like_prompt_echo:
        if chinese_reason:
            reason = chinese_reason
        elif score_match:
            reason = "符合文字标准，判定放行" if passed else "不符合文字标准，判定拦截"
        else:
            reason = "模型未返回有效质检结果，请重新质检"
    elif looks_like_english_analysis:
        reason = "模型未返回JSON，已根据分析文本恢复判定"
    else:
        reason = chinese_reason or cleaned or "模型未返回可解析评价"
    reason = reason.replace("溅溅", "飞溅")
    recovered_from_reason = False
    raw_lower = raw.lower()
    if reason in ("模型未返回有效质检结果，请重新质检", "模型未返回JSON，已根据分析文本恢复判定"):
        fail_terms = (
            "dirty",
            "stain",
            "stains",
            "splatter",
            "splash",
            "overflow",
            "not clean",
            "unqualified",
            "fail",
            "intercept",
            "below 8",
            "must be below 8",
        )
        pass_terms = (
            "meets the standards",
            "meets all",
            "clean",
            "pass",
            "qualified",
            "high score",
            "score: 9",
            "score = 9",
            "score 9",
        )
        if any(term in raw_lower for term in fail_terms):
            passed = False
            recovered_from_reason = True
            score = 6.5 if score < 0.1 else min(score, 7.0)
            reason = "模型未返回JSON，但分析显示存在清洁或出品问题，判定拦截"
        elif any(term in raw_lower for term in pass_terms):
            passed = True
            recovered_from_reason = True
            score = 8.8 if score < 8.0 else score
            reason = "模型未返回JSON，但分析显示符合标准，判定放行"
    if any(marker in reason for marker in ("判定放行", "符合文字标准", "完全符合", "符合标准", "放行")) and not any(
        marker in reason for marker in ("不符合", "拦截", "不合格")
    ):
        passed = True
        recovered_from_reason = True
        if score < 8.0:
            score = 8.5
    elif any(marker in reason for marker in ("判定拦截", "不符合", "不合格", "拦截")):
        passed = False
        recovered_from_reason = True
        if score >= 8.0:
            score = 7.0
    # Free-form analysis is useful for diagnostics, but never safe enough to
    # authorize or score a dish. A valid JSON retry must replace this result.
    return {
        "score": 0.0,
        "pass": False,
        "reason": "模型返回格式异常，无法可靠评分，请重新质检",
        "dimension_scores": _fallback_dimension_scores(0.0, "模型返回格式异常，无法可靠评分"),
        "parse_error": True,
    }


def _apply_rule_overrides(result: dict, dish_name: str) -> dict:
    reason = str(result.get("reason", ""))
    if dish_name == "东坡肉" and "西兰花" in reason and any(
        marker in reason
        for marker in ("缺失", "没有", "不足", "发黄", "散乱", "脱离", "不完整", "不协调")
    ):
        if result.get("dimension_scores"):
            result["dimension_scores"]["side"]["score"] = min(result["dimension_scores"]["side"]["score"], 5.0)
            result["score"] = _weighted_score(result["dimension_scores"])
        result["score"] = min(float(result.get("score", 0.0)), 7.5)
        result["pass"] = False
    if dish_name == "凉拌黄瓜" and any(
        marker in reason
        for marker in ("掉到盘外", "落在桌面", "桌面上", "脱离主体", "斜插散落", "摆盘不合格")
    ):
        if result.get("dimension_scores"):
            result["dimension_scores"]["plating"]["score"] = min(result["dimension_scores"]["plating"]["score"], 5.0)
            result["dimension_scores"]["cleanliness"]["score"] = min(result["dimension_scores"]["cleanliness"]["score"], 6.0)
            result["score"] = _weighted_score(result["dimension_scores"])
        result["score"] = min(float(result.get("score", 0.0)), 7.0)
        result["pass"] = False
    if dish_name == "胡萝卜炒西兰花" and any(
        marker in reason
        for marker in ("掉到盘外", "落在桌面", "桌面上", "外溢", "油点", "残渣", "污染", "盘边不洁")
    ):
        if result.get("dimension_scores"):
            result["dimension_scores"]["cleanliness"]["score"] = min(result["dimension_scores"]["cleanliness"]["score"], 4.0)
            result["dimension_scores"]["plating"]["score"] = min(result["dimension_scores"]["plating"]["score"], 6.0)
            result["score"] = _weighted_score(result["dimension_scores"])
        result["score"] = min(float(result.get("score", 0.0)), 7.0)
        result["pass"] = False

    scores = result.get("dimension_scores") or {}
    applicable_scores = {
        key: float(item.get("score", 0.0))
        for key, item in scores.items()
        if isinstance(item, dict) and item.get("applicable", True)
    }
    low_sixes = sum(value <= 6.0 for value in applicable_scores.values())
    low_sevens = sum(value <= 7.0 for value in applicable_scores.values())
    severe_core = any(applicable_scores.get(key, 10.0) <= 5.0 for key in ("main", "plating"))
    severe_dirty = applicable_scores.get("cleanliness", 10.0) <= 4.0

    # A severe defect cannot be averaged away by unrelated high dimensions.
    cap = None
    if result.get("hard_fail") or severe_core or severe_dirty or low_sixes >= 2:
        cap = 6.5
    elif low_sevens >= 3:
        cap = 6.8
    elif result.get("pass") is False:
        cap = 7.5
    if cap is not None:
        result["score"] = min(float(result.get("score", 0.0)), cap)

    result["pass"] = bool(result.get("pass", False)) and float(result.get("score", 0.0)) >= 8.0
    return result


def _parse_fact_check(raw: str) -> dict:
    cleaned = str(raw or "").strip()
    if "</think>" in cleaned:
        cleaned = cleaned.split("</think>")[-1].strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    decoder = json.JSONDecoder()
    for index, char in enumerate(cleaned):
        if char != "{":
            continue
        try:
            data, _ = decoder.raw_decode(cleaned[index:])
            if isinstance(data, dict):
                return data
        except Exception:
            continue
    return {}


def _visible_quality_facts(client, image_part: dict, dish_name: str) -> dict:
    prompts = {
        "胡萝卜炒西兰花": """只观察待检图，只输出 JSON：
{"broccoli_fresh_intact":布尔值,"carrot_visible":布尔值,"severe_dirt_or_scatter":布尔值}。
broccoli_fresh_intact 指西兰花翠绿完整、没有明显焦黑发黄；carrot_visible 指可见橙色胡萝卜片；
severe_dirt_or_scatter 只在盘外或桌面有食材，或有大面积油污酱汁时为 true。""",
        "砂锅大闸蟹": """只观察待检图，只输出 JSON：
{"dark_brown_mushrooms_visible":布尔值,"two_crabs_intact":布尔值,"outer_rim_has_many_brown_stains":布尔值,"green_onion_visible":布尔值}。
dark_brown_mushrooms_visible 只指圆形或伞状深褐色香菇，浅黄色笋片不算；two_crabs_intact 指两只蟹壳无贯穿裂口、无明显断肢；
outer_rim_has_many_brown_stains 只在最外侧浅色平坦锅沿有多处褐色飞溅时为 true。""",
        "凉拌黄瓜": """只观察待检图，只输出 JSON：
{"cucumber_fresh_intact":布尔值,"one_or_two_loose_pieces":布尔值,"plating_severely_messy":布尔值,"plate_severely_dirty":布尔值}。
one_or_two_loose_pieces 只指主体基本码放整齐但有 1 至 2 条脱离队列；plating_severely_messy 指多条杂乱堆放、不成形；
plate_severely_dirty 只指大片酱汁拖痕、许多飞点或残渣，少量汁点不算严重。""",
        "东坡肉": """只观察待检图，只输出 JSON：
{"pork_intact":布尔值,"broccoli_ring_complete":布尔值,"green_onion_on_meat":布尔值,"plate_severely_dirty":布尔值}。
pork_intact 指五花肉块方正完整；broccoli_ring_complete 指西兰花数量充足且形成围边；
green_onion_on_meat 只指肉块中央绿色小葱；plate_severely_dirty 只在白盘有多处酱汁拖痕油污时为 true。""",
        "清蒸鱼": """只观察待检图，只输出 JSON：
{"fish_surface_severely_broken":布尔值,"green_onion_or_ginger_on_center":布尔值}。
fish_surface_severely_broken 只在鱼身表面大面积不规则鱼皮脱落、鱼肉碎裂外露时为 true；
三四道平行、边缘整齐的烹饪刀口属于正常，必须为 false。green_onion_or_ginger_on_center 只看鱼身中央是否实际铺有成束葱姜丝，裸鱼身为 false。""",
        "地三鲜": """只观察待检图，不要照抄文字标准，只输出 JSON：
{"potato_visible":布尔值,"eggplant_visible":布尔值,"green_pepper_visible":布尔值,"large_dark_sauce_pool":布尔值,"obvious_burning":布尔值,"rim_severely_dirty":布尔值}。
potato_visible、eggplant_visible、green_pepper_visible 分别表示实际看见金黄土豆块、紫色茄子块、绿色青椒块。
large_dark_sauce_pool：深棕液体在食材周围形成宽广连续液面，明显遮盖白色盘底并浸到食材底部；仅薄薄挂在食材表面、盘底只有窄小汁圈时必须为 false。
obvious_burning：土豆、茄子或青椒有明显黑褐焦斑、焦黑边或软烂；紫色茄子皮不能算焦黑。
rim_severely_dirty：白色外盘沿有多处酱汁飞溅、连续拖痕或明显挂汁；盘内少量薄汁不算。""",
    }
    prompt = prompts.get(dish_name)
    if not prompt:
        return {}

    def ask(question: str) -> dict:
        response = _chat_completion(
            client,
            messages=[{"role": "user", "content": [image_part, {"type": "text", "text": question}]}],
            max_tokens=1000,
            json_mode=True,
        )
        message = response.choices[0].message
        raw = (message.content or "").strip() or (getattr(message, "reasoning_content", "") or "").strip()
        return _parse_fact_check(raw)

    if dish_name == "地三鲜":
        condition_facts = ask("""只观察图片，不参考任何文字标准。只输出 JSON：
{"large_dark_sauce_pool":布尔值,"ingredients_only_lightly_coated":布尔值,"obvious_burnt_black_edges":布尔值,"rim_has_sauce_smears":布尔值}。
large_dark_sauce_pool：盘底有连续大面积深棕色液体，覆盖大量白色盘底并浸到食材底部；ingredients_only_lightly_coated：酱汁主要薄薄挂在食材表面，盘底仅少量汁；两者不能同时为 true。
obvious_burnt_black_edges 只指土豆、茄子或青椒有明显焦黑边，不把紫色茄子皮算焦黑。rim_has_sauce_smears 只看外圈白色盘沿。""")
        ingredient_facts = ask("""只观察图片并确认地三鲜三种主料。只输出 JSON：
{"potato_visible":布尔值,"eggplant_visible":布尔值,"green_pepper_visible":布尔值}。
分别只在实际看到金黄色土豆块、紫色茄子块、绿色青椒块时为 true。""")
        facts = {**condition_facts, **ingredient_facts}
        facts["obvious_burning"] = facts.get("obvious_burnt_black_edges")
        facts["rim_severely_dirty"] = facts.get("rim_has_sauce_smears")
    else:
        facts = ask(prompt)
    print(f"[DEBUG visible-facts] {dish_name}: {facts}")
    return facts


def _apply_visible_quality_rules(result: dict, dish_name: str, facts: dict) -> dict:
    if not facts:
        return result
    scores = result.get("dimension_scores") or _fallback_dimension_scores(9.0, "按可见事实评分")
    adjustments = []
    rejects = []
    adjusted_keys = set()

    def set_score(key: str, score: float, reason: str):
        item = scores.setdefault(key, {"score": score, "reason": reason, "applicable": True})
        item.update(score=float(score), reason=reason, applicable=True)
        adjusted_keys.add(key)

    if dish_name == "胡萝卜炒西兰花":
        if facts.get("broccoli_fresh_intact") is False or facts.get("severe_dirt_or_scatter") is True:
            rejects.append("主体发黄焦黑或盘外污染严重")
        elif facts.get("carrot_visible") is False:
            set_score("side", 5, "缺少标准要求的胡萝卜片")
            set_score("plating", 8, "补齐配菜后造型更完整")
            adjustments.append("补配胡萝卜片并整理西兰花造型")
    elif dish_name == "砂锅大闸蟹":
        if facts.get("two_crabs_intact") is False or facts.get("outer_rim_has_many_brown_stains") is True:
            rejects.append("蟹体破损或锅沿污染严重")
        else:
            if facts.get("dark_brown_mushrooms_visible") is False:
                set_score("side", 6, "缺少标准要求的香菇配菜")
                adjustments.append("补配香菇并调整配菜位置")
            if facts.get("green_onion_visible") is False:
                set_score("garnish", 6, "未见标准要求的青葱段")
                adjustments.append("补放青葱段")
    elif dish_name == "凉拌黄瓜":
        if facts.get("cucumber_fresh_intact") is False or facts.get("plating_severely_messy") is True or facts.get("plate_severely_dirty") is True:
            rejects.append("主体、摆盘或盘面存在严重问题")
        elif facts.get("one_or_two_loose_pieces") is True:
            set_score("plating", 6, "一至两条黄瓜脱离主体队列")
            set_score("cleanliness", 8, "盘面有少量汁点需擦净")
            adjustments.append("收拢散落黄瓜条并擦净少量汁点")
    elif dish_name == "东坡肉":
        if facts.get("pork_intact") is False or facts.get("plate_severely_dirty") is True:
            rejects.append("主体破损或盘面污染严重")
        else:
            if facts.get("broccoli_ring_complete") is False:
                set_score("side", 5, "西兰花缺失或未形成完整围边")
                set_score("plating", 8, "补齐围边后造型更完整")
                adjustments.append("补齐西兰花围边并均匀环绕肉块")
            if facts.get("green_onion_on_meat") is False:
                set_score("garnish", 5, "肉块中央缺少绿色葱花")
                adjustments.append("在肉块中央补放葱花")
    elif dish_name == "清蒸鱼":
        if facts.get("fish_surface_severely_broken") is True:
            rejects.append("鱼皮鱼肉大面积破损散碎")
        elif facts.get("green_onion_or_ginger_on_center") is False:
            set_score("garnish", 3, "鱼身中央缺少葱姜丝")
            set_score("plating", 9, "补齐小料后完成出品")
            adjustments.append("补上葱姜丝并均匀铺在鱼身中央")
    elif dish_name == "地三鲜":
        missing = []
        if facts.get("potato_visible") is False:
            missing.append("土豆")
        if facts.get("eggplant_visible") is False:
            missing.append("茄子")
        if facts.get("green_pepper_visible") is False:
            missing.append("青椒")
        if missing:
            set_score("main", 4, f"缺少主要食材：{'、'.join(missing)}")
            rejects.append(f"缺少主要食材{'、'.join(missing)}")
        if facts.get("obvious_burning") is True:
            set_score("main", 4, "食材有明显焦黑或软烂")
            rejects.append("食材明显焦糊")
        if facts.get("large_dark_sauce_pool") is True:
            set_score("sauce", 3, "盘底形成大面积深色汤汁池")
            set_score("plating", 7, "大量汤汁淹到食材底部")
            rejects.append("大面积深色汤汁池")
        if facts.get("rim_severely_dirty") is True:
            set_score("cleanliness", 3, "白色外盘沿有明显挂汁污渍")
            rejects.append("盘沿明显挂汁")

    if rejects:
        for key, item in scores.items():
            if key not in adjusted_keys and item.get("applicable", True):
                item["score"] = max(float(item.get("score", 0.0)), 9.0)
        result.update(
            {
                "dimension_scores": scores,
                "score": min(7.5, _weighted_score(scores)),
                "pass": False,
                "hard_fail": True,
                "reason": "、".join(rejects) + "，不符合出品标准",
            }
        )
        result.pop("needs_adjustment", None)
        result.pop("adjustment", None)
        return result
    if adjustments:
        # Rebuild the unaffected dimensions from a normal-quality baseline;
        # an earlier free-form score must not turn one repairable defect into a reject.
        for key, item in scores.items():
            if key not in adjusted_keys and item.get("applicable", True):
                item["score"] = max(float(item.get("score", 0.0)), 9.0)
        weighted_score = _weighted_score(scores)
        result.update(
            {
                "dimension_scores": scores,
                # Repairable deviations form a separate business band: the
                # dish may proceed only after the stated front-of-house fix.
                "score": max(8.0, min(8.5, weighted_score)),
                "pass": True,
                "hard_fail": False,
                "needs_adjustment": True,
                "adjustment": "；".join(adjustments),
            }
        )
        result["reason"] = f"轻微出品偏差，服务员出餐前需整改：{result['adjustment']}"
    return result


def _fact_check_defects(client, image_part: dict, dish_name: str, reference_part: dict | None = None) -> dict:
    questions = {
        "东坡肉": """只观察 B 待检图。只输出 JSON：
{"green_onion_on_meat":布尔值,"broccoli_forms_complete_ring":布尔值,"white_plate_visibly_dirty":布尔值}。
green_onion_on_meat 只指肉块正上方或肉块堆中央实际可见的绿色小葱圈，白芝麻和外圈西兰花不算。
broccoli_forms_complete_ring 指西兰花数量充足并环绕肉块形成整齐围边。
white_plate_visibly_dirty 指白色盘面或盘沿有明显酱汁拖痕油污。""",
        "砂锅大闸蟹": """比较 B 待检图与 A 合格图。只输出 JSON：
{"rim_materially_dirtier":布尔值,"shell_materially_more_cracked":布尔值,"green_onion_missing":布尔值}。
只判断 B 是否相对 A 存在明显缺陷。""",
        "清蒸鱼": """比较 B 待检图与 A 合格图。只输出 JSON：
{"fish_materially_damaged":布尔值,"garnish_materially_misplaced":布尔值,"plate_materially_dirtier":布尔值}。
fish_materially_damaged：B 的鱼皮鱼肉相对 A 明显开裂、散碎或大面积脱落。
garnish_materially_misplaced：B 的葱姜丝相对 A 明显偏离鱼身中央、堆到鱼身之外或散乱。
plate_materially_dirtier：B 的白色外盘沿相对 A 有明显更多汤汁飞点、拖痕或残渣；盘内正常酱汁池不算脏污。""",
        "凉拌黄瓜": """比较 B 待检图与 A 合格图。只输出 JSON：
{"plating_materially_messier":布尔值,"plate_materially_dirtier":布尔值,"garnish_materially_more_scattered":布尔值}。
只判断 B 是否相对 A 存在明显缺陷。""",
    }
    prompt = questions.get(dish_name)
    if not prompt:
        return {}
    content = []
    if reference_part is not None and dish_name != "东坡肉":
        content.extend(
            [
                {"type": "text", "text": "A 合格标准图："},
                reference_part,
                {"type": "text", "text": "B 待检图："},
            ]
        )
    content.extend([image_part, {"type": "text", "text": prompt}])
    response = _chat_completion(
        client,
        messages=[
            {
                "role": "user",
                "content": content,
            }
        ],
        max_tokens=1000,
        json_mode=True,
    )
    message = response.choices[0].message
    raw = (message.content or "").strip() or (getattr(message, "reasoning_content", "") or "").strip()
    facts = _parse_fact_check(raw)
    if dish_name == "东坡肉":
        facts = {
            "green_onion_visible": facts.get("green_onion_on_meat"),
            "broccoli_inadequate": not facts.get("broccoli_forms_complete_ring")
            if isinstance(facts.get("broccoli_forms_complete_ring"), bool)
            else None,
            "plate_dirty": facts.get("white_plate_visibly_dirty"),
        }
    elif dish_name == "砂锅大闸蟹":
        facts = {
            "rim_dirty": facts.get("rim_materially_dirtier"),
            "shell_cracked": facts.get("shell_materially_more_cracked"),
            "green_onion_visible": not facts.get("green_onion_missing")
            if isinstance(facts.get("green_onion_missing"), bool)
            else None,
        }
    elif dish_name == "凉拌黄瓜":
        facts = {
            "neat_square": not facts.get("plating_materially_messier")
            if isinstance(facts.get("plating_materially_messier"), bool)
            else None,
            "plate_sauce_dirty": facts.get("plate_materially_dirtier"),
            "garnish_scattered": facts.get("garnish_materially_more_scattered"),
        }
    elif dish_name == "清蒸鱼":
        facts = {
            "fish_damaged": facts.get("fish_materially_damaged"),
            "garnish_misplaced": facts.get("garnish_materially_misplaced"),
            "plate_dirty": facts.get("plate_materially_dirtier"),
        }
    print(f"[DEBUG fact-check] {dish_name}: {facts}")
    return facts


def _apply_fact_check(result: dict, dish_name: str, facts: dict) -> dict:
    if not facts:
        return result
    parse_error = bool(result.get("parse_error"))
    scores = result.get("dimension_scores") or {}
    if parse_error:
        scores = _fallback_dimension_scores(9.0, "结构化视觉复核正常基线")

    def lower(key: str, score: float, reason: str):
        if key not in scores:
            return
        scores[key]["score"] = min(float(scores[key].get("score", 0.0)), score)
        scores[key]["reason"] = reason
        scores[key]["applicable"] = True

    issues = []
    if dish_name == "东坡肉":
        if facts.get("green_onion_visible") is False:
            lower("garnish", 2.0, "肉块上未见标准要求的绿色葱花")
            issues.append("葱花小料缺失")
        if facts.get("broccoli_inadequate") is True:
            lower("side", 4.0, "西兰花数量不足且未形成围边")
            issues.append("西兰花围边不足")
        if facts.get("plate_dirty") is True:
            lower("cleanliness", 4.0, "白色盘面有明显酱汁油污")
            issues.append("盘面清洁不合格")
            result["hard_fail"] = True
    elif dish_name == "砂锅大闸蟹":
        if facts.get("shell_cracked") is True:
            lower("main", 4.0, "蟹壳有明显贯穿裂口")
            issues.append("蟹壳明显破裂")
            result["hard_fail"] = True
        if facts.get("green_onion_visible") is False:
            lower("garnish", 3.0, "未见标准要求的绿色葱段")
            issues.append("未见葱段")
        if facts.get("rim_dirty") is True:
            lower("cleanliness", 3.0, "浅色锅沿有多处褐色污渍")
            issues.append("锅沿明显脏污")
            result["hard_fail"] = True
    elif dish_name == "凉拌黄瓜":
        if facts.get("neat_square") is False:
            lower("main", 6.0, "黄瓜长短不一且未整齐码放")
            lower("plating", 5.0, "黄瓜凌乱堆放不成方形")
            issues.append("黄瓜未整齐码成方形")
        if facts.get("garnish_scattered") is True:
            lower("garnish", 5.0, "小料散落到黄瓜外的盘面")
            issues.append("小料散落")
        if facts.get("plate_sauce_dirty") is True:
            lower("sauce", 5.0, "酱汁在白色盘面明显拖洒")
            lower("cleanliness", 3.0, "盘面有大面积酱汁和油点")
            issues.append("盘面酱汁油污明显")
            result["hard_fail"] = True
    elif dish_name == "清蒸鱼":
        if facts.get("fish_damaged") is True:
            lower("main", 4.0, "鱼皮鱼肉明显开裂散碎")
            issues.append("鱼身破损散碎")
            result["hard_fail"] = True
        if facts.get("garnish_misplaced") is True:
            lower("garnish", 4.0, "葱姜丝偏离鱼身中央且散乱")
            lower("plating", 5.0, "小料偏置导致摆盘失衡")
            issues.append("葱姜丝位置不合格")
        if facts.get("plate_dirty") is True:
            lower("cleanliness", 3.0, "白色外盘沿有明显汤渍残渣")
            issues.append("盘沿明显脏污")
            result["hard_fail"] = True

    if issues:
        result["dimension_scores"] = scores
        result["score"] = _weighted_score(scores)
        result["pass"] = False
        result["reason"] = "、".join(issues) + "，不符合出品标准"
        if parse_error:
            result["parse_error"] = False
    return result


def _has_positive_marker(text: str, markers: tuple[str, ...]) -> bool:
    for marker in markers:
        for match in re.finditer(re.escape(marker), text):
            prefix = text[max(0, match.start() - 10) : match.start()]
            if any(negation in prefix for negation in ("没有", "无", "未见", "不是", "并非", "不含", "缺少", "不能看到")):
                continue
            return True
    return False


def _parse_identified_dish(raw: str, candidates: list[str]) -> str | None:
    cleaned = raw.strip()
    if "</think>" in cleaned:
        cleaned = cleaned.split("</think>")[-1].strip()
    if " response" in cleaned:
        cleaned = cleaned.split(" response")[-1].strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()

    try:
        data = json.loads(cleaned)
        dish_name = str(data.get("dish_name", "")).strip()
        if dish_name in candidates:
            return dish_name
    except Exception:
        pass

    for match in re.findall(r"\{[^{}]*\}", cleaned, re.DOTALL):
        try:
            data = json.loads(match)
            dish_name = str(data.get("dish_name", "")).strip()
            if dish_name in candidates:
                return dish_name
        except Exception:
            continue

    normalized = cleaned.strip("`'\"。；，、 \n\t")
    if normalized in candidates:
        return normalized

    first_line = normalized.splitlines()[0].strip() if normalized else ""
    if first_line in candidates:
        return first_line

    pork_markers = ("红烧肉", "红亮肉块", "方形肉块", "五花肉", "肉块")
    broccoli_markers = ("西兰花", "绿花菜", "花球", "小朵蔬菜")
    carrot_markers = ("胡萝卜", "萝卜片", "橙色片", "橙色配菜")
    crab_markers = ("螃蟹", "蟹壳", "蟹身", "蟹脚")
    has_pork_marker = _has_positive_marker(cleaned, pork_markers)
    if "东坡肉" in candidates and has_pork_marker:
        return "东坡肉"
    if (
        "胡萝卜炒西兰花" in candidates
        and _has_positive_marker(cleaned, broccoli_markers)
        and not has_pork_marker
    ):
        return "胡萝卜炒西兰花"
    if "砂锅大闸蟹" in candidates and _has_positive_marker(cleaned, crab_markers):
        if _has_positive_marker(cleaned, broccoli_markers) or _has_positive_marker(cleaned, carrot_markers):
            return "胡萝卜炒西兰花" if "胡萝卜炒西兰花" in candidates else None
        return "砂锅大闸蟹"

    positive_mentions = []
    for name in candidates:
        for match in re.finditer(re.escape(name), cleaned):
            prefix = cleaned[max(0, match.start() - 4) : match.start()]
            if any(negation in prefix for negation in ("非", "不是", "并非", "不应", "不是一道")):
                continue
            positive_mentions.append((match.start(), name))
    if positive_mentions:
        return sorted(positive_mentions)[0][1]

    return None


def _dish_matches_visual_clues(dish_name: str, raw: str) -> bool:
    crab_markers = ("螃蟹", "蟹壳", "蟹身", "蟹脚")
    broccoli_markers = ("西兰花", "绿花菜", "花球", "小朵蔬菜")
    carrot_markers = ("胡萝卜", "萝卜片", "橙色片", "橙色配菜")
    pork_markers = ("东坡肉", "肉块", "方形肉", "五花肉", "红烧肉")
    has_crab = _has_positive_marker(raw, crab_markers)
    has_broccoli = _has_positive_marker(raw, broccoli_markers)
    has_carrot = _has_positive_marker(raw, carrot_markers)
    has_pork = _has_positive_marker(raw, pork_markers)

    if dish_name == "东坡肉":
        return not (has_crab and not has_pork)
    if dish_name == "砂锅大闸蟹":
        return not ((has_broccoli or has_carrot) and not has_crab)
    return True


def _correct_identified_dish(dish_name: str, raw: str, candidates: list[str]) -> str:
    broccoli_markers = ("西兰花", "绿花菜", "花球", "小朵蔬菜")
    carrot_markers = ("胡萝卜", "萝卜片", "橙色片", "橙色配菜")
    pork_markers = ("红烧肉", "红亮肉块", "方形肉块", "五花肉", "肉块")
    crab_markers = ("螃蟹", "蟹壳", "蟹身", "蟹脚")
    has_broccoli = _has_positive_marker(raw, broccoli_markers)
    has_carrot = _has_positive_marker(raw, carrot_markers)
    has_pork = _has_positive_marker(raw, pork_markers)
    has_crab = _has_positive_marker(raw, crab_markers)

    if (
        dish_name == "砂锅大闸蟹"
        and "胡萝卜炒西兰花" in candidates
        and (has_broccoli or has_carrot)
        and not has_crab
    ):
        return "胡萝卜炒西兰花"
    if (
        dish_name == "胡萝卜炒西兰花"
        and "东坡肉" in candidates
        and has_broccoli
        and has_pork
    ):
        return "东坡肉"
    return dish_name


def identify_dish(image_path: str, candidates: list[str]) -> str:
    if not candidates:
        raise ValueError("数据库中没有可识别的候选菜品")

    candidate_standards = dict(_load_candidate_standards(candidates))
    candidate_text = "\n".join(
        f"- {name}：{candidate_standards.get(name) or _identity_rule_for_dish(name)}"
        for name in candidates
    )
    prompt = f"""你是一位菜品识别专家。请只观察本次上传的待识别图片，判断图片中的菜品是以下哪一道。

候选菜品及建档标准：
{candidate_text}

要求：
- 从候选列表中选一道最匹配的菜名
- 候选菜品来自数据库，可能包含刚建档的新菜；不得限制为预设菜品类别
- 必须先按颜色、形状和组织结构识别图片中实际可见的主体食材，再与每道菜的“菜品组成”和“主料要求”匹配
- 主体食材的组合优先级最高，其次才看配菜、围边、小料、酱汁、容器和摆盘
- 酱色、容器和“切成块状”不能代替食材身份；蔬菜块不能因为酱色深就判断为肉块
- 例如地三鲜应同时核对土豆、茄子、青椒；东坡肉应核对有肥瘦层次的五花肉块和西兰花围边，茄子块不是肉块
- 只能输出候选列表中完整、准确的菜名；不要输出列表外菜名
- 只输出 JSON，不要分析、不要解释、不要 Markdown
- JSON 格式必须为：{{"dish_name": "候选菜名之一"}}"""

    content = [
        {"type": "text", "text": "待识别图片："},
        _image_message_part(image_path),
        {"type": "text", "text": prompt},
    ]

    from openai import OpenAI

    client = OpenAI(base_url=OMNI_URL, api_key="dummy")
    resp = _chat_completion(
        client,
        messages=[
            {
                "role": "user",
                "content": content,
            }
        ],
        max_tokens=800,
        json_mode=True,
    )
    choice = resp.choices[0]
    msg = choice.message
    raw = (msg.content or "").strip()
    if not raw:
        raw = (getattr(msg, "reasoning_content", "") or "").strip()
    print(f"[DEBUG identify] finish_reason={choice.finish_reason} len={len(raw)}")
    print(f"[DEBUG identify] 原始返回:\n{raw}")

    if choice.finish_reason == "length":
        print("[WARN identify] 输出被截断，可能无法提取菜名")

    parsed_name = _parse_identified_dish(raw, candidates)
    if parsed_name:
        parsed_name = _correct_identified_dish(parsed_name, raw, candidates)
        if not _dish_matches_visual_clues(parsed_name, raw):
            raise ValueError(f"菜品识别结果与视觉主体冲突，请重新上传或手动复核。模型输出：{raw[:120]}")
        print(f"[DEBUG identify] 解析结果: {parsed_name}")
        return parsed_name

    raise ValueError("模型未返回可解析的候选菜名，请重新识别")


def inspect_dish(image_path: str, dish_name: str) -> dict:
    """质检一道菜，返回 {"score": float, "pass": bool, "reason": str}。"""
    try:
        test_image_part = _image_message_part(image_path)
    except ValueError as exc:
        return {"score": 0, "pass": False, "reason": str(exc)}

    standard = _load_standard(dish_name)
    reference_path = _reference_path_for_dish(dish_name)
    dish_guidance = DISH_SPECIFIC_GUIDANCE.get(dish_name, "")

    if MOCK:
        return {"score": 8.5, "pass": True, "reason": "mock结果-外观合格"}

    prompt = f"""你是一位严苛但务实的高端中餐品膳官。必须直接输出最终 JSON，不要先分析。

今日审核菜品：【{dish_name}】
文字考核标准：{standard}
菜品专属说明：{dish_guidance or "无"}

请根据“文字考核标准”评判唯一提供的待质检图片。只能描述图片中实际看见的内容，禁止把文字标准中要求的食材当成已经存在。

直接输出一行 JSON。禁止输出思考过程、分析过程、英文、Markdown 或编号。必须使用下面结构，dimension_scores 每项 0-10 分：

{{
  "dimension_scores": {{
    "main": {{"score": 0, "applicable": true, "reason": "主体食材评价"}},
    "side": {{"score": 0, "applicable": true, "reason": "配菜围边评价"}},
    "garnish": {{"score": 0, "applicable": true, "reason": "小料评价"}},
    "sauce": {{"score": 0, "applicable": true, "reason": "汤汁酱汁评价"}},
    "plating": {{"score": 0, "applicable": true, "reason": "摆盘评价"}},
    "cleanliness": {{"score": 0, "applicable": true, "reason": "清洁评价"}}
  }},
  "hard_fail": false,
  "pass": false,
  "reason": "中文总评"
}}

注意：
- 评分以文字考核标准为主，参考图为辅
- 总分由系统按权重计算，你只负责给六个维度各自打 0-10 分
- 权重：主体30%，配菜/围边20%，小料10%，汤汁/酱汁15%，摆盘15%，清洁10%
- 该菜确实没有某个维度时将 applicable 设为 false；不适用项不参与加权，绝不能因“无配菜”给10分
- 不要按两张图是否“一模一样”打分；拍摄角度、构图、配菜位置、葱段方向、汤汁自然分布可以不同
- 质检必须逐项核对：主体食材、完整度、色泽火候、摆盘形态、小料/配菜/围边、汤汁或酱汁状态、盘边/锅沿/容器边缘清洁度
- 小料/配菜也要检查：东坡肉看西兰花围边，清蒸鱼看葱姜丝，砂锅大闸蟹看香菇笋片葱段，凉拌黄瓜看蒜末/辣椒/酱汁，胡萝卜炒西兰花看胡萝卜片
- 若某道菜有指定配菜/围边/小料，必须检查是否存在、位置是否正确、是否完整新鲜、是否散落；不能只评价主菜
- 东坡肉必须在判断中检查西兰花围边和葱花小料：西兰花缺失、数量明显不足、发黄、脱离围边或摆放散乱，都要在 reason 中说明并扣分
- 只要主体食材正确，且完整度/色泽/摆盘/小料/清洁度符合文字标准，就可以给高分或放行
- 若待质检图片与合格参考图在整体出品标准上都合格，不要因为自然形态、遮挡、汤汁特征或细微摆放差异扣分
- 对“锅沿洁净、盘边洁净、容器边缘洁净”类标准要严格；明显油渍、汤汁飞溅、食材残渣或脏污必须低于8分并拦截
- 任何菜品若主体食材、小料或酱汁明显掉到盘外/容器外/可见桌面，或出现单独食材脱离标准摆盘区域，应低于8分并拦截
- 出现文字标准中的硬性拦截问题时 hard_fail 必须为 true；严重问题不能靠其他维度高分抵消
- 评分需严格对照标准，不可凭感觉给分
- 预估加权总分 8 分及以上 pass 为 true，低于 8 分 pass 为 false；硬性拦截问题必须 pass=false
- 每个分项 reason 不超过 18 个中文字
- 总 reason 不超过 45 个中文字
- 只输出 JSON，不要输出分析、编号、Markdown、英文或任何其他文字"""

    # Multi-image calls occasionally described the reference as the test image.
    # The database standard already captures the reference, so scoring gets one image.
    content = [
        {"type": "text", "text": "待质检图片（这是本次唯一需要评分的图片）："},
        test_image_part,
        {"type": "text", "text": prompt},
    ]

    from openai import OpenAI

    client = OpenAI(base_url=OMNI_URL, api_key="dummy")
    resp = _chat_completion(
        client,
        messages=[
            {
                "role": "user",
                "content": content,
            }
        ],
        max_tokens=5000,
        json_mode=True,
    )
    choice = resp.choices[0]
    msg = choice.message
    raw = (msg.content or "").strip()

    # 部分 vLLM 推理解析器会把最终答案单独放进 reasoning_content 之外的字段，
    # 若 content 为空则回退到 reasoning_content
    if not raw:
        raw = (getattr(msg, "reasoning_content", "") or "").strip()

    print(f"[DEBUG] finish_reason={choice.finish_reason} len={len(raw)}")
    print(f"[DEBUG] 完整原始返回:\n{raw}")

    if choice.finish_reason == "length":
        print("[WARN] 输出被 max_tokens 截断，JSON 可能未生成，请调大 max_tokens")

    # 推理模型输出 <think>思考</think>答案，只取 </think> 之后的最终JSON
    if "</think>" in raw:
        raw = raw.split("</think>")[-1].strip()

    result = _parse_inspection_result(raw)
    if not _has_real_dimension_scores(result):
        retry_prompt = f"""只输出合法 JSON，不要解释。
菜名：{dish_name}
文字标准：{standard}
请看待质检图片，按六维打分。字段固定为 main、side、garnish、sauce、plating、cleanliness。
JSON 示例：
{{"dimension_scores":{{"main":{{"score":8,"reason":"主体评价"}},"side":{{"score":8,"reason":"配菜评价"}},"garnish":{{"score":8,"reason":"小料评价"}},"sauce":{{"score":8,"reason":"酱汁评价"}},"plating":{{"score":8,"reason":"摆盘评价"}},"cleanliness":{{"score":8,"reason":"清洁评价"}}}},"pass":true,"reason":"中文总评"}}"""
        retry_content = [
            {"type": "text", "text": "待质检图片（唯一评分对象）："},
            test_image_part,
            {"type": "text", "text": retry_prompt},
        ]
        try:
            retry_resp = _chat_completion(
                client,
                messages=[{"role": "user", "content": retry_content}],
                max_tokens=1200,
                json_mode=True,
            )
            retry_msg = retry_resp.choices[0].message
            retry_raw = (retry_msg.content or "").strip() or (getattr(retry_msg, "reasoning_content", "") or "").strip()
            print(f"[DEBUG retry] finish_reason={retry_resp.choices[0].finish_reason} len={len(retry_raw)}")
            print(f"[DEBUG retry] 原始返回:\n{retry_raw}")
            retry_result = _parse_inspection_result(retry_raw)
            if _has_real_dimension_scores(retry_result):
                result = retry_result
        except Exception as exc:
            print(f"[WARN retry] 六维评分重试失败: {exc}")
    try:
        reference_part = (
            _image_message_part(reference_path)
            if reference_path and reference_path.exists()
            else None
        )
        facts = _fact_check_defects(client, test_image_part, dish_name, reference_part)
        result = _apply_fact_check(result, dish_name, facts)
    except Exception as exc:
        print(f"[WARN fact-check] 可见缺陷复核失败: {exc}")
    result = _enforce_required_dimensions(result, dish_name)
    try:
        visible_facts = _visible_quality_facts(client, test_image_part, dish_name)
        result = _apply_visible_quality_rules(result, dish_name, visible_facts)
    except Exception as exc:
        print(f"[WARN visible-facts] 通用缺陷分级失败: {exc}")
    return _apply_rule_overrides(result, dish_name)


def inspect_with_identification(image_path: str, candidates: list[str]) -> dict:
    """两步独立调用：先识别菜品，再质检打分。
    返回 {"dish_name": str, "score": float, "pass": bool, "reason": str}"""
    if not candidates:
        raise ValueError("数据库中没有可识别的候选菜品")

    print(f"[STEP 1] 识别菜品，候选：{candidates}")
    dish_name = identify_dish(image_path, candidates)
    print(f"[STEP 1] 识别结果：{dish_name}")

    print(f"[STEP 2] 质检菜品：{dish_name}")
    result = inspect_dish(image_path, dish_name)
    print(f"[STEP 2] 质检结果：{result}")

    result["dish_name"] = dish_name
    return result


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
