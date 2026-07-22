import html
import json
import os
import re
import sqlite3
import time
from datetime import date
from pathlib import Path

import streamlit as st


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "restaurant.db"
REFERENCE_DIR = BASE_DIR / "菜品质检照片" / "菜品JPG"

MOCK_REPORT = """1. 今日销售战报
今日出菜流程已完成记录，重点菜品整体表现稳定。

2. 品控质量看板
今日发现少量摆盘与盘边清洁问题，已进入后厨复盘清单。

3. 经营管理建议
明日出餐前加强盘面复查，重点关注盘边油渍、围边完整度和主料摆放规整度。"""


def _date_text_input(label, key):
    default = date.today().strftime("%Y-%m-%d")
    value = st.text_input(label, value=st.session_state.get(key, default), key=key)
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        st.warning("日期格式请填写为 YYYY-MM-DD，例如 2026-07-21。")
        return date.today()


def _load_summary(report_date=None):
    try:
        from report_aggregator import aggregate_date

        return aggregate_date(report_date)
    except Exception as exc:
        st.warning(f"数据聚合暂用 mock：{exc}")
        return {
            "intercepts": [
                {
                    "timestamp": "19:30",
                    "dish_name": "东坡肉",
                    "score": 6.8,
                    "reason": "盘边有油渍",
                    "image_path": "test.jpg",
                }
            ]
        }


def _write_report(summary):
    try:
        from report_writer import write_daily_report

        return write_daily_report(summary)
    except Exception as exc:
        st.warning(f"Nemotron 日报暂用 mock：{exc}")
        return MOCK_REPORT


def _make_card(summary):
    try:
        from report_visualizer import (
            analyze_intercepts_with_omni,
            build_improvement_card,
        )

        items = analyze_intercepts_with_omni(summary)
        return build_improvement_card(items)
    except Exception as exc:
        st.warning(f"改进事项卡暂用 mock：{exc}")
        return ""


def _safe_filename(name):
    safe = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", str(name).strip())
    return safe.strip("_") or f"dish_{time.time_ns()}"


def _load_dish_names(db_path=BASE_DIR / "restaurant.db"):
    try:
        import sqlite3

        conn = sqlite3.connect(db_path)
        names = [r[0] for r in conn.execute("SELECT name FROM dishes ORDER BY id")]
        conn.close()
        return names or ["清蒸鱼", "东坡肉", "凉拌黄瓜", "砂锅大闸蟹", "胡萝卜炒西兰花"]
    except Exception:
        return ["清蒸鱼", "东坡肉", "凉拌黄瓜", "砂锅大闸蟹", "胡萝卜炒西兰花"]


def _load_dish_profiles(db_path=DB_PATH):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, name, standard, cost FROM dishes ORDER BY id"
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def _load_recent_record_dates(limit=5):
    try:
        conn = sqlite3.connect(DB_PATH)
        rows = conn.execute(
            """
            SELECT date(timestamp) AS record_date, COUNT(*) AS total
            FROM records
            WHERE timestamp IS NOT NULL AND date(timestamp) IS NOT NULL
            GROUP BY date(timestamp)
            ORDER BY record_date DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        conn.close()
        return [(row[0], row[1]) for row in rows]
    except Exception:
        return []


def _reference_image_for_dish(dish_name):
    built_in = {
        "东坡肉": "dongpo_good.jpg",
        "砂锅大闸蟹": "crab_good.jpg",
        "清蒸鱼": "steamed_fish_good.jpg",
        "凉拌黄瓜": "cucumber_good.jpg",
        "胡萝卜炒西兰花": "broccoli_good.jpg",
    }
    candidates = []
    if dish_name in built_in:
        candidates.append(REFERENCE_DIR / built_in[dish_name])
    safe_name = _safe_filename(dish_name)
    for suffix in (".jpg", ".jpeg", ".png", ".webp"):
        candidates.append(REFERENCE_DIR / f"{safe_name}{suffix}")
        candidates.append(REFERENCE_DIR / f"{dish_name}{suffix}")
    return next((path for path in candidates if path.exists()), None)

def _save_upload(uploaded, index=0):
    suffix = Path(uploaded.name).suffix or ".jpg"
    tmp_dir = BASE_DIR / "uploads"
    tmp_dir.mkdir(exist_ok=True)
    save_path = tmp_dir / f"upload_{time.time_ns()}_{index}{suffix}"
    save_path.write_bytes(uploaded.getbuffer())
    return save_path


def _save_reference_image(uploaded, dish_name):
    suffix = Path(uploaded.name).suffix.lower() or ".jpg"
    if suffix not in (".jpg", ".jpeg", ".png", ".webp"):
        suffix = ".jpg"
    REFERENCE_DIR.mkdir(parents=True, exist_ok=True)
    save_path = REFERENCE_DIR / f"{_safe_filename(dish_name)}{suffix}"
    save_path.write_bytes(uploaded.getbuffer())
    return save_path


def _run_inspection(image_path, business_date=None, candidates=None):
    from orchestrator import process_dish

    return process_dish(str(image_path), None, business_date, candidates=candidates)


def _identify_uploaded_dish(image_path, candidates):
    from dish_inspector import identify_dish

    return identify_dish(str(image_path), candidates)


def _parse_standard_json(raw):
    cleaned = str(raw or "").strip()
    if "</think>" in cleaned:
        cleaned = cleaned.split("</think>")[-1].strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    try:
        return json.loads(cleaned)
    except Exception:
        decoder = json.JSONDecoder()
        for idx, char in enumerate(cleaned):
            if char != "{":
                continue
            try:
                data, _ = decoder.raw_decode(cleaned[idx:])
                return data
            except Exception:
                continue
    raise ValueError("模型未返回可解析的建档 JSON")


def _format_standard(data):
    fields = [
        ("菜品组成", "composition"),
        ("主菜/主料要求", "main_requirements"),
        ("配菜/围边要求", "side_requirements"),
        ("小料要求", "garnish_requirements"),
        ("汤汁/酱汁要求", "sauce_requirements"),
        ("色泽/火候要求", "color_cooking_requirements"),
        ("摆盘要求", "plating_requirements"),
        ("盘边/容器清洁要求", "cleanliness_requirements"),
    ]
    parts = []
    for label, key in fields:
        value = str(data.get(key, "")).strip()
        if value:
            parts.append(f"{label}：{value}")
    hard_rules = data.get("hard_fail_rules", [])
    if isinstance(hard_rules, str):
        hard_rules = [hard_rules]
    hard_text = "；".join(str(rule).strip() for rule in hard_rules if str(rule).strip())
    if hard_text:
        parts.append(f"硬性拦截规则：{hard_text}")
    return "；".join(parts)


def _generate_dish_standard(image_path, dish_name, notes=""):
    from dish_inspector import OMNI_MODEL, OMNI_URL, _image_message_part
    from openai import OpenAI

    prompt = f"""你是高端中餐后厨出品质检标准制定员。请根据这张合格标准图，为新菜生成可执行的质检标准草案。

菜名：{dish_name}
人工补充说明：{notes or "无"}

请特别注意：菜品标准要描述“这道菜由什么组成”，不能只写主体食材。比如红烧肉/东坡肉应写清由红亮肉块和西兰花围边组成，小料是肉块上的葱花，酱汁颜色、包裹状态和是否洒出也要检查。

只输出 JSON，不要 Markdown、编号、分析过程或英文。JSON 字段必须是：
{{
  "composition": "菜品由哪些部分组成，包括主菜、配菜/围边、小料、汤汁/酱汁",
  "main_requirements": "主菜或主料的形态、完整度、大小、位置要求",
  "side_requirements": "配菜或围边的种类、位置、数量、完整度要求；没有则写无",
  "garnish_requirements": "小料在哪里、是否均匀、是否缺失或散落",
  "sauce_requirements": "汤汁或酱汁的颜色、多少、包裹状态、是否飞溅外溢",
  "color_cooking_requirements": "色泽、火候、新鲜度要求",
  "plating_requirements": "整体摆盘形态、集中度、整齐度、是否允许自然差异",
  "cleanliness_requirements": "盘边、锅沿、容器边缘、可见桌面的清洁要求",
  "hard_fail_rules": ["低于8分并拦截的硬性问题"],
  "short_prompt": "60字以内中文质检提示"
}}"""

    client = OpenAI(base_url=OMNI_URL, api_key="dummy")
    resp = client.chat.completions.create(
        model=OMNI_MODEL,
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "合格标准图："},
                    _image_message_part(image_path),
                    {"type": "text", "text": prompt},
                ],
            }
        ],
        temperature=0,
        max_tokens=3000,
    )
    msg = resp.choices[0].message
    raw = (msg.content or "").strip() or (getattr(msg, "reasoning_content", "") or "").strip()
    data = _parse_standard_json(raw)
    return {
        "standard": _format_standard(data),
        "short_prompt": str(data.get("short_prompt", "")).strip(),
        "raw": data,
    }


def _save_dish_profile(dish_name, cost, standard, reference_upload):
    if not dish_name.strip():
        raise ValueError("请填写菜名")
    if not standard.strip():
        raise ValueError("请填写质检标准")
    reference_path = _save_reference_image(reference_upload, dish_name)
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        INSERT INTO dishes (name, standard, cost)
        VALUES (?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET
            standard=excluded.standard,
            cost=excluded.cost
        """,
        (dish_name.strip(), standard.strip(), float(cost)),
    )
    conn.commit()
    conn.close()
    return reference_path


def _delete_dish_profile(dish_name):
    conn = sqlite3.connect(DB_PATH)
    conn.execute("DELETE FROM dishes WHERE name=?", (dish_name,))
    conn.commit()
    conn.close()


def _clean_reason(reason):
    reason_raw = str(reason)
    if "<think" in reason_raw or " response" in reason_raw or "<｜end▁of▁thinking｜>" in reason_raw:
        reason_raw = reason_raw.split("</think>")[-1] if "</think>" in reason_raw else reason_raw
        reason_raw = reason_raw.replace(" response", "").strip()
    reason_raw = re.sub(r"</?p[^>]*>", "", reason_raw, flags=re.IGNORECASE)
    reason_raw = re.sub(r"</?div[^>]*>", "", reason_raw, flags=re.IGNORECASE)
    return "<br>".join(
        html.escape(s.strip()) for s in reason_raw.replace("。", "。\n").split("\n") if s.strip()
    )


def _clean_plain_text(value):
    text = str(value)
    text = re.sub(r"</?p[^>]*>", "", text, flags=re.IGNORECASE)
    text = re.sub(r"</?div[^>]*>", "", text, flags=re.IGNORECASE)
    return html.escape(text.strip(), quote=True)


def _render_dimension_scores(dimension_scores):
    labels = {
        "main": "主体",
        "side": "配菜/围边",
        "garnish": "小料",
        "sauce": "汤汁/酱汁",
        "plating": "摆盘",
        "cleanliness": "清洁",
    }
    if not isinstance(dimension_scores, dict) or not dimension_scores:
        return ""
    rows = []
    for key, label in labels.items():
        item = dimension_scores.get(key, {})
        if not isinstance(item, dict):
            continue
        if item.get("applicable") is False:
            score = "不适用"
        else:
            score = html.escape(str(item.get("score", "")), quote=True)
        reason = html.escape(str(item.get("reason", "")), quote=True)
        rows.append(f'<div class="score-row"><span>{label}</span><strong>{score}</strong><em>{reason}</em></div>')
    if not rows:
        return ""
    return f'<div class="dimension-scores">{"".join(rows)}</div>'


def _render_inspection_result(result):
    image_col, detail_col = st.columns([1, 3], gap="medium")
    image_bytes = result.get("image_bytes")
    image_path = result.get("image_path")
    if image_bytes:
        image_col.image(image_bytes, use_container_width=True)
    elif image_path and Path(str(image_path)).exists():
        image_col.image(str(image_path), use_container_width=True)
    else:
        image_col.info("图片未保存")
    passed = bool(result.get("passed", result.get("pass", False)))
    needs_adjustment = passed and bool(result.get("needs_adjustment"))
    state_class = "warning" if needs_adjustment else ("success" if passed else "failure")
    status = "调整后放行" if needs_adjustment else ("放行" if passed else "拦截")
    dish = html.escape(str(result.get("dish_name", "识别失败")))
    score = html.escape(str(result.get("score", 0)))
    reason_html = _clean_reason(result.get("reason", ""))
    dimension_html = _render_dimension_scores(result.get("dimension_scores"))
    action = _clean_plain_text(result.get("action", ""))
    action_html = f"质检结论：{status}。{action}"
    if result.get("parse_error"):
        action_html = f"{action_html} 请重新质检或换一张更清晰图片。"
    detail_col.markdown(
        f"""
        <div class="batch-result {state_class}">
            <h3>{dish}</h3>
            <div class="score">{score} 分</div>
            <div class="reason-block">{reason_html}</div>
            {dimension_html}
            <div class="action-text">{action_html}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _logout():
    for key in ("daily_report", "improvement_card", "summary", "inspection_results"):
        st.session_state.pop(key, None)
    st.session_state["quality_uploader_version"] = 0
    st.session_state["authenticated"] = False
    st.session_state["current_page"] = "portal"
    st.rerun()


st.set_page_config(
    page_title="悦膳 · AI 后厨品控与经营看板",
    page_icon="🍽️",
    layout="wide",
)

st.markdown(
    """
    <style>
    :root {
        --terracotta: #B5651D;
        --terracotta-dark: #814315;
        --cream: #f8f3eb;
    }
    html, body, [class*="css"], .stApp {
        font-family: "Noto Sans CJK SC", "Microsoft YaHei", "PingFang SC", system-ui, sans-serif;
    }
    .stApp {
        background: radial-gradient(circle at 50% 0%, #fffaf3 0%, var(--cream) 55%, #f2e9dd 100%);
    }
    .block-container {padding-top: 2rem; padding-bottom: 3rem; max-width: 1240px;}
    .hero {
        position: relative;
        overflow: hidden;
        background: linear-gradient(135deg, #c8782f 0%, #a6531c 48%, #713916 100%);
        padding: 2.8rem 3rem; border-radius: 22px; color: #fff;
        margin-bottom: 2.4rem; box-shadow: 0 16px 38px rgba(112,57,22,.24);
    }
    .hero::after {
        content: ""; position: absolute; width: 260px; height: 260px;
        right: -70px; top: -120px; border-radius: 50%;
        background: rgba(255,255,255,.08);
    }
    .hero h1 {
        position: relative; margin: 0; font-size: clamp(2rem, 3vw, 2.8rem);
        font-weight: 800; letter-spacing: 1px; text-shadow: 0 3px 12px rgba(70,30,8,.28);
    }
    .hero p {position: relative; margin: .75rem 0 0; opacity: .94; font-size: 1.05rem;}
    .hero .badge {
        position: relative; display: inline-block; margin-top: 1.2rem; padding: .4rem 1rem;
        background: rgba(255,255,255,.15); border: 1px solid rgba(255,255,255,.32);
        border-radius: 999px; font-size: .86rem; backdrop-filter: blur(10px);
        -webkit-backdrop-filter: blur(10px); box-shadow: inset 0 1px rgba(255,255,255,.18);
    }
    .stTabs [data-baseweb="tab-list"] {display: none;}
    .stTabs [data-baseweb="tab-panel"] {padding-top: 0;}
    .section-title {{
        font-size: 1.15rem; font-weight: 700; color: #7c2d12;
        margin: 1.2rem 0 .6rem; padding-left: .6rem;
        border-left: 4px solid #ea580c;
    }}
    .stButton>button {{
        border-radius: 12px; font-weight: 700; padding: .55rem 1.6rem;
        background: linear-gradient(120deg,#b91c1c,#ea580c); color: #fff; border: none;
        box-shadow: 0 4px 14px rgba(185,28,28,.28); transition: transform .08s ease;
    }}
    .stButton>button:hover {{background: linear-gradient(120deg,#991b1b,#c2410c); color:#fff;}}
    .stButton>button:active {{transform: translateY(1px);}}
    div[data-testid="stMetric"] {{
        background: #fff; border: 1px solid #efe4dc; border-radius: 14px;
        padding: 1rem 1.2rem; box-shadow: 0 3px 12px rgba(0,0,0,.05);
    }}
    div[data-testid="stMetricValue"] {{color: #7c2d12;}}
    .card {{
        background: #fff; border: 1px solid #efe4dc; border-radius: 16px;
        padding: 1.4rem 1.6rem; box-shadow: 0 3px 14px rgba(0,0,0,.05);
    }}
    section[data-testid="stFileUploader"] {{
        background:#fff; border:1px dashed #e0b8a0; border-radius:14px; padding:.6rem;
    }}
    .login-title {text-align:center; color:#713916; margin:0 0 .35rem; font-size:1.7rem;}
    .login-subtitle {text-align:center; color:#85766b; margin-bottom:1.6rem;}
    div[data-testid="stForm"] {
        padding: 1.8rem 2rem 1.5rem; background: rgba(255,255,255,.92);
        border: 1px solid rgba(181,101,29,.16); border-radius: 16px;
        box-shadow: 0 14px 34px rgba(91,55,27,.11);
    }
    div[data-testid="stTextInput"] input {
        border: 1px solid #ddcabb; border-radius: 10px; background: #fffdfa;
        box-shadow: inset 0 1px 3px rgba(81,48,24,.06);
        transition: border-color .2s ease, box-shadow .2s ease, background .2s ease;
    }
    div[data-testid="stTextInput"] input:hover {border-color:#c89467;}
    div[data-testid="stTextInput"] input:focus {
        border-color: var(--terracotta); background:#fff;
        box-shadow: 0 0 0 3px rgba(181,101,29,.14), inset 0 1px 2px rgba(81,48,24,.04);
    }
    div[data-testid="InputInstructions"] {display: none !important;}
    div[data-testid="stTextInput"] input[type="password"] ~ button:first-of-type {
        display: none !important;
    }
    div[data-testid="stForm"] button {
        min-height: 2.8rem; margin-top:.45rem; color:#fff; border:none;
        background: linear-gradient(135deg, #c6742a, var(--terracotta) 55%, #914812);
        box-shadow: 0 7px 16px rgba(181,101,29,.24);
        transition: transform .2s ease, box-shadow .2s ease, filter .2s ease;
    }
    div[data-testid="stForm"] button:hover {
        color:#fff; transform:translateY(-2px); filter:brightness(.94);
        box-shadow:0 10px 20px rgba(181,101,29,.3);
    }
    .test-account {
        margin-top:1rem; padding:.7rem 1rem; text-align:center; color:#98623a;
        background:#fff3e4; border:1px solid #f2d7b8; border-radius:11px; font-size:.82rem;
    }
    @media (max-width: 768px) {
        .block-container {padding:1rem 1rem 2rem;}
        .hero {padding:2rem 1.5rem; margin-bottom:1.5rem; border-radius:17px;}
        .hero h1 {font-size:1.75rem;}
        div[data-testid="stForm"] {padding:1.35rem 1.2rem;}
    }
    .module-nav-spacer {height: 2.75rem;}
    .portal-column {
        position: relative; height: 100%; cursor: pointer; border-radius: 20px;
        transition: transform .25s ease;
    }
    .portal-column:hover {transform: translateY(-6px);}
    .portal-card {
        position: relative; overflow: hidden; min-height: 250px; height: 100%;
        padding: 2rem; background: linear-gradient(145deg,#fffdf9,#fff);
        border: 1px solid #eadfd4; border-radius: 16px;
        box-shadow: 0 8px 24px rgba(91,55,27,.10);
        transition: box-shadow .25s ease, border-color .25s ease;
    }
    .portal-card::before {content:"";position:absolute;inset:0 0 auto;height:6px;background:var(--card-accent);}
    .portal-column:hover .portal-card {box-shadow:0 18px 36px rgba(91,55,27,.18);border-color:var(--card-accent);}
    .portal-icon {display:flex;align-items:center;justify-content:center;width:68px;height:68px;margin-bottom:1.2rem;border-radius:50%;background:var(--icon-bg);font-size:2.25rem;}
    .portal-card h3 {margin:0 0 .8rem;color:#713916;font-size:1.35rem;font-weight:800;}
    .portal-card p {margin:0;color:#6f6861;line-height:1.8;font-size:.96rem;}
    .portal-column + div[data-testid="stButton"] {position:absolute;inset:0;z-index:5;}
    .portal-column + div[data-testid="stButton"] button {width:100%;height:100%;opacity:0;cursor:pointer;}
    .portal-kitchen {--card-accent:#b5651d;--icon-bg:#f8e5d2;}
    .portal-report {--card-accent:#287f7a;--icon-bg:#dcefeb;}
    .portal-profile {--card-accent:#7c3aed;--icon-bg:#ede9fe;}
    header[data-testid="stHeader"], footer, #MainMenu, .stDeployButton {display:none!important;}
    .block-container {padding-top:2.5rem!important;}
    .function-card {background:#fffdf9;border:1px solid #eadfd4;border-radius:16px;padding:1.5rem;box-shadow:0 8px 24px rgba(91,55,27,.09);}
    .result-card {min-height:220px;border-radius:16px;padding:1.7rem;border:1px solid #eadfd4;background:#fffdf9;box-shadow:0 8px 24px rgba(91,55,27,.09);}
    .result-card.success {background:#edf8f1;border-color:#a9d8b8;color:#17663a;}
    .result-card.failure {background:#fff0ed;border-color:#efb3a8;color:#a52d20;}
    .result-score {font-size:2.6rem;font-weight:800;margin:.5rem 0;}
    .report-section {margin-bottom:1rem;padding:1.25rem 1.4rem;background:#fffdf9;border:1px solid #eadfd4;border-radius:14px;box-shadow:0 5px 16px rgba(91,55,27,.07);}
    .report-section h4 {margin:0 0 .55rem;color:#814315;}
    .report-section p {margin:0;color:#5f5852;line-height:1.8;white-space:pre-wrap;}
    .batch-result {margin-bottom:1rem;padding:1rem;border-radius:16px;border:1px solid #eadfd4;background:#fffdf9;box-shadow:0 7px 20px rgba(91,55,27,.08);}
    .batch-result.success {background:#edf8f1;border-color:#a9d8b8;}
    .batch-result.warning {background:#fff8e6;border-color:#e3bd64;}
    .batch-result.failure {background:#fff0ed;border-color:#efb3a8;}
    .batch-result h3 {margin:.1rem 0 .35rem;color:#4a3426;}
    .batch-result .score {font-size:1.7rem;font-weight:800;color:#713916;}
    .batch-result p {margin:.35rem 0;color:#5f5852;line-height:1.65;}
    .batch-result .reason-block {margin:.45rem 0;padding:.5rem .8rem;background:rgba(255,255,255,.65);border-radius:10px;color:#4a3426;line-height:1.75;font-size:.93rem;}
    .dimension-scores {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:.45rem;margin:.65rem 0;}
    .score-row {display:grid;grid-template-columns:4.8rem 2.4rem 1fr;align-items:center;gap:.45rem;padding:.42rem .55rem;border-radius:9px;background:rgba(255,255,255,.55);color:#4a3426;font-size:.82rem;}
    .score-row span {font-weight:700;color:#713916;}
    .score-row strong {font-size:.92rem;color:#814315;}
    .score-row em {font-style:normal;color:#625850;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
    .batch-result .action-text {margin-top:.5rem;font-weight:600;font-size:.9rem;color:#814315;}
    @media (max-width:768px){.portal-card{min-height:210px}.block-container{padding:1rem!important;}.dimension-scores{grid-template-columns:1fr}.score-row{grid-template-columns:4.8rem 2.4rem 1fr;}}
    </style>
    """,
    unsafe_allow_html=True,
)

if "authenticated" not in st.session_state:
    st.session_state["authenticated"] = False
if "current_page" not in st.session_state:
    st.session_state["current_page"] = "portal"
if "quality_uploader_version" not in st.session_state:
    st.session_state["quality_uploader_version"] = 0

if not st.session_state["authenticated"]:
    st.markdown(
        """
        <div class="hero">
            <h1>🍽️ 悦膳 · AI 后厨品控与经营看板</h1>
            <p>出菜实时质检 · 智能分流放行 · 一键生成经营日报与后厨整改卡</p>
            <span class="badge">让每一道出品都对得起食客的期待</span>
        </div>
        """,
        unsafe_allow_html=True,
    )
    _, login_col, _ = st.columns([1, 1.15, 1])
    with login_col:
        st.markdown('<h2 class="login-title">欢迎登录</h2>', unsafe_allow_html=True)
        st.markdown('<div class="login-subtitle">登录后进入悦膳智能管理平台</div>', unsafe_allow_html=True)
        with st.form("login_form"):
            username = st.text_input("账号", placeholder="请输入账号")
            password = st.text_input("密码", type="password", placeholder="请输入密码")
            submitted = st.form_submit_button("登录", use_container_width=True)
        if submitted:
            if username == "admin" and password == "123456":
                for key in ("daily_report", "improvement_card", "summary", "inspection_results"):
                    st.session_state.pop(key, None)
                st.session_state["quality_uploader_version"] = 0
                st.session_state["authenticated"] = True
                st.session_state["current_page"] = "portal"
                st.rerun()
            else:
                st.error("账号或密码错误，请使用下方测试账号登录。")
        st.markdown(
            '<div class="test-account">测试账号：admin　测试密码：123456</div>',
            unsafe_allow_html=True,
        )
    st.stop()

if st.session_state["current_page"] == "portal":
    _, portal_logout_col = st.columns([5, 1])
    with portal_logout_col:
        if st.button("退出登录", key="portal_logout", use_container_width=True):
            _logout()
    st.markdown(
        """
        <div class="hero">
            <h1>🍽️ 悦膳 · 智能管理平台</h1>
            <p>请选择需要进入的业务模块</p>
            <span class="badge">后厨品控与经营管理一站协同</span>
        </div>
        """,
        unsafe_allow_html=True,
    )
    kitchen_col, report_col, profile_col = st.columns(3, gap="large")
    with kitchen_col:
        st.markdown('<div class="portal-column portal-kitchen"><div class="portal-card"><div class="portal-icon">👨‍🍳</div><h3>后厨实时质检</h3><p>上传菜品照片，完成 AI 出品质检、智能评分与放行拦截。</p></div></div>', unsafe_allow_html=True)
        if st.button("打开后厨实时质检", key="open_quality", use_container_width=True):
            st.session_state["current_page"] = "quality"
            st.rerun()
    with report_col:
        st.markdown('<div class="portal-column portal-report"><div class="portal-card"><div class="portal-icon">📊</div><h3>经营管理看板</h3><p>汇总经营数据，生成经营日报与后厨明日改进事项卡。</p></div></div>', unsafe_allow_html=True)
        if st.button("打开经营管理看板", key="open_dashboard", use_container_width=True):
            st.session_state["current_page"] = "dashboard"
            st.rerun()
    with profile_col:
        st.markdown('<div class="portal-column portal-profile"><div class="portal-card"><div class="portal-icon">🧾</div><h3>新菜建档</h3><p>上传标准图，生成可编辑质检标准，确认后进入菜品库。</p></div></div>', unsafe_allow_html=True)
        if st.button("打开新菜建档", key="open_profile", use_container_width=True):
            st.session_state["current_page"] = "profile"
            st.rerun()
    st.stop()

st.markdown('<div class="module-nav-spacer"></div>', unsafe_allow_html=True)
nav_col, logout_col = st.columns([5, 1])
with nav_col:
    if st.button("← 返回模块入口"):
        st.session_state["current_page"] = "portal"
        st.rerun()
with logout_col:
    if st.button("退出登录", use_container_width=True):
        _logout()

st.markdown(
    f"""
    <div class="hero">
        <h1>{'👨‍🍳 后厨实时质检' if st.session_state['current_page'] == 'quality' else ('📊 经营管理看板' if st.session_state['current_page'] == 'dashboard' else '🧾 新菜建档')}</h1>
        <p>{'AI 出品评分 · 智能放行拦截 · 质检记录入库' if st.session_state['current_page'] == 'quality' else ('经营数据聚合 · 智能日报 · 后厨整改建议' if st.session_state['current_page'] == 'dashboard' else '标准图解析 · 质检规则生成 · 人工确认入库')}</p>
        <span class="badge">悦膳智能管理平台</span>
    </div>
    """,
    unsafe_allow_html=True,
)

if st.session_state["current_page"] == "quality":
    st.markdown('<div class="section-title">批量出菜质检</div>', unsafe_allow_html=True)
    candidates = _load_dish_names()
    inspection_date = _date_text_input("本批次出菜日期", key="inspection_date_text")
    uploaded_files = st.file_uploader(
        "上传菜品照片，系统将自动识别菜品并依次质检",
        type=["jpg", "jpeg", "png", "webp"],
        accept_multiple_files=True,
        key=f"quality_uploader_{st.session_state['quality_uploader_version']}",
    )
    if len(uploaded_files) > 10:
        st.warning("当前批次图片较多，将按上传顺序处理前 10 张。")
        uploaded_files = uploaded_files[:10]

    inspect_col, clear_result_col = st.columns([2, 1])
    with inspect_col:
        do_inspect = st.button("🔍 开始批量质检", use_container_width=True)
    with clear_result_col:
        if st.button("清空本批结果", use_container_width=True):
            st.session_state.pop("inspection_results", None)
            st.rerun()
    results_area = st.container()
    if do_inspect:
        if not uploaded_files:
            st.warning("请先上传菜品照片")
        else:
            st.session_state["inspection_results"] = []
            progress = st.progress(0, text=f"正在检测第 1/{len(uploaded_files)} 张…")
            for index, uploaded in enumerate(uploaded_files, start=1):
                progress.progress(
                    (index - 1) / len(uploaded_files),
                    text=f"正在检测第 {index}/{len(uploaded_files)} 张…",
                )
                image_path = None
                try:
                    image_path = _save_upload(uploaded, index)
                    result = _run_inspection(image_path, inspection_date, candidates=candidates)
                    result["business_date"] = inspection_date.strftime("%Y-%m-%d")
                    result["image_path"] = str(image_path)
                    st.session_state["inspection_results"].append(result)
                except Exception as exc:
                    result = {
                        "dish_name": "识别失败",
                        "business_date": inspection_date.strftime("%Y-%m-%d"),
                        "score": 0,
                        "passed": False,
                        "reason": str(exc),
                        "action": "本张图片未入库，请重试",
                        "image_path": str(image_path) if image_path else "",
                    }
                    st.session_state["inspection_results"].append(result)
                with results_area:
                    _render_inspection_result(result)
                progress.progress(index / len(uploaded_files), text=f"已完成第 {index}/{len(uploaded_files)} 张")
            st.session_state["quality_uploader_version"] += 1
            st.rerun()
    elif st.session_state.get("inspection_results"):
        for result in st.session_state["inspection_results"]:
            with results_area:
                _render_inspection_result(result)
    else:
        st.markdown('<div class="result-card"><h3>等待批量质检</h3><p>上传多张照片后开始检测，识别结果与质检结果将按出菜顺序逐张显示。</p></div>', unsafe_allow_html=True)

elif st.session_state["current_page"] == "profile":
    st.markdown('<div class="section-title">新菜标准建档</div>', unsafe_allow_html=True)
    form_col, preview_col = st.columns([1.15, 1], gap="large")
    with form_col:
        dish_name = st.text_input("菜名", placeholder="例如：红烧肉")
        cost = st.number_input("单份成本（元）", min_value=0.0, value=0.0, step=1.0)
        notes = st.text_area(
            "人工补充说明",
            placeholder="例如：这道菜由红烧肉和西兰花组成，红烧肉上面有葱花，酱汁红亮且不能洒到盘边。",
            height=110,
        )
        reference_upload = st.file_uploader(
            "上传合格标准图",
            type=["jpg", "jpeg", "png", "webp"],
            accept_multiple_files=False,
            key="profile_reference_upload",
        )

        gen_col, clear_col = st.columns([2, 1])
        with gen_col:
            generate_standard = st.button("生成质检标准草案", use_container_width=True)
        with clear_col:
            if st.button("清空草案", use_container_width=True):
                for key in ("profile_standard", "profile_short_prompt", "profile_raw_standard"):
                    st.session_state.pop(key, None)
                st.rerun()

        if generate_standard:
            if not dish_name.strip():
                st.warning("请先填写菜名")
            elif reference_upload is None:
                st.warning("请上传合格标准图")
            else:
                tmp_path = _save_upload(reference_upload, "profile")
                with st.spinner("正在根据标准图生成质检标准…"):
                    try:
                        generated = _generate_dish_standard(tmp_path, dish_name.strip(), notes)
                        st.session_state["profile_standard"] = generated["standard"]
                        st.session_state["profile_short_prompt"] = generated["short_prompt"]
                        st.session_state["profile_raw_standard"] = generated["raw"]
                    except Exception as exc:
                        st.error(f"标准生成失败：{exc}")

        standard_value = st.text_area(
            "质检标准（可人工修改）",
            value=st.session_state.get("profile_standard", ""),
            height=260,
            placeholder="生成后可在这里人工修改，确认后保存入库。",
        )
        short_prompt_value = st.text_area(
            "60字以内质检提示（可选）",
            value=st.session_state.get("profile_short_prompt", ""),
            height=85,
            placeholder="例如：核对肉块、西兰花围边、葱花、酱汁和盘边清洁。",
        )
        save_profile = st.button("保存新菜档案", use_container_width=True)
        if save_profile:
            if reference_upload is None:
                st.warning("请上传合格标准图")
            else:
                final_standard = standard_value.strip()
                if short_prompt_value.strip():
                    final_standard = f"{final_standard}；质检提示：{short_prompt_value.strip()}" if final_standard else short_prompt_value.strip()
                try:
                    reference_path = _save_dish_profile(dish_name, cost, final_standard, reference_upload)
                    st.success(f"已保存：{dish_name.strip()}，标准图：{reference_path.name}")
                    st.session_state["profile_standard"] = final_standard
                    st.session_state["profile_short_prompt"] = short_prompt_value.strip()
                except Exception as exc:
                    st.error(f"保存失败：{exc}")

    with preview_col:
        if reference_upload is not None:
            st.image(reference_upload.getvalue(), caption="合格标准图", use_container_width=True)
        raw_standard = st.session_state.get("profile_raw_standard")
        if raw_standard:
            st.markdown('<div class="section-title">结构化草案</div>', unsafe_allow_html=True)
            st.json(raw_standard)
        else:
            st.markdown('<div class="result-card"><h3>等待生成标准</h3><p>上传标准图并填写菜名后，系统会生成菜品组成、主菜配菜、小料、酱汁、摆盘和硬性拦截规则。</p></div>', unsafe_allow_html=True)

    st.markdown('<div class="section-title">当前菜品库</div>', unsafe_allow_html=True)
    try:
        dish_profiles = _load_dish_profiles()
    except Exception as exc:
        dish_profiles = []
        st.warning(f"菜品库读取失败：{exc}")
    if not dish_profiles:
        st.info("当前还没有菜品档案。")
    else:
        for item in dish_profiles:
            with st.expander(f"{item['name']} · 成本 {float(item.get('cost') or 0):.1f} 元", expanded=False):
                image_col, info_col, action_col = st.columns([1, 2.2, .7], gap="medium")
                reference_path = _reference_image_for_dish(item["name"])
                with image_col:
                    if reference_path:
                        st.image(str(reference_path), caption="合格标准图", use_container_width=True)
                    else:
                        st.info("暂无标准图")
                with info_col:
                    st.markdown(f"**菜名：** {item['name']}")
                    st.markdown(f"**单份成本：** {float(item.get('cost') or 0):.1f} 元")
                    st.markdown("**质检标准：**")
                    st.write(item.get("standard", ""))
                with action_col:
                    st.markdown("**操作**")
                    confirm_key = f"confirm_delete_{item['id']}"
                    if st.session_state.get(confirm_key):
                        st.warning("确认删除？")
                        if st.button("确认删除", key=f"delete_yes_{item['id']}", use_container_width=True):
                            _delete_dish_profile(item["name"])
                            st.session_state.pop(confirm_key, None)
                            st.success(f"已删除：{item['name']}")
                            st.rerun()
                        if st.button("取消", key=f"delete_no_{item['id']}", use_container_width=True):
                            st.session_state.pop(confirm_key, None)
                            st.rerun()
                    elif st.button("删除", key=f"delete_dish_{item['id']}", use_container_width=True):
                        st.session_state[confirm_key] = True
                        st.rerun()

elif st.session_state["current_page"] == "dashboard":
    report_date = _date_text_input("经营报告日期", key="report_date_text")
    if st.button("📈 生成经营报告", use_container_width=True):
        with st.spinner("正在聚合数据…"):
            summary = _load_summary(report_date)
        if int(summary.get("total_dishes", 0)) == 0:
            for key in ("daily_report", "improvement_card"):
                st.session_state.pop(key, None)
            st.session_state["summary"] = summary
            st.session_state["empty_report_date"] = report_date.strftime("%Y-%m-%d")
        else:
            st.session_state.pop("empty_report_date", None)
            with st.spinner("正在生成日报…"):
                report = _write_report(summary)
            with st.spinner("正在生成后厨改进事项卡…"):
                card_path = _make_card(summary)
            st.session_state["daily_report"] = report
            st.session_state["improvement_card"] = card_path
            st.session_state["summary"] = summary

    summary = st.session_state.get("summary")
    if summary is None:
        st.info("确认经营报告日期后点击“生成经营报告”，生成后将在这里展示经营指标、日报和改进事项卡。")
    elif int(summary.get("total_dishes", 0)) == 0:
        empty_date = st.session_state.get("empty_report_date", summary.get("date", "所选日期"))
        st.info(f"{empty_date} 还没有菜品质检记录，请先到后厨实时质检上传并完成检测。")
        recent_dates = _load_recent_record_dates()
        if recent_dates:
            recent_text = "；".join(f"{day}：{count} 条" for day, count in recent_dates)
            st.caption(f"数据库最近有记录的日期：{recent_text}")
    else:
        total = int(summary.get("total_dishes", 0))
        pass_count = int(summary.get("pass_count", 0))
        rate = f"{pass_count / total * 100:.0f}%" if total else "0%"
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("总出菜数", f"{total} 份")
        c2.metric("合格率", rate)
        c3.metric("平均分", f"{summary.get('avg_score', 0.0)}")
        c4.metric("损耗金额", f"{summary.get('waste_amount', 0.0)} 元")

        col_report, col_card = st.columns([1.1, 1], gap="large")
        with col_report:
            st.markdown('<div class="section-title">经营日报</div>', unsafe_allow_html=True)
            report_text = st.session_state["daily_report"]
            sections = []
            for title in ["今日销售战报", "品控质量看板", "经营管理建议"]:
                marker = next((item for item in [f"1. {title}", f"2. {title}", f"3. {title}"] if item in report_text), None)
                if marker:
                    start = report_text.find(marker) + len(marker)
                    next_positions = [report_text.find(f"{idx}. ", start) for idx in range(1, 4)]
                    next_positions = [pos for pos in next_positions if pos >= 0]
                    end = min(next_positions) if next_positions else len(report_text)
                    sections.append((title, report_text[start:end].strip()))
            if not sections:
                sections = [("经营日报", report_text)]
            for title, body in sections:
                st.markdown(f'<div class="report-section"><h4>{title}</h4><p>{body}</p></div>', unsafe_allow_html=True)
        with col_card:
            st.markdown('<div class="section-title">后厨明日改进事项卡</div>', unsafe_allow_html=True)
            card = st.session_state.get("improvement_card")
            if card and Path(card).exists():
                st.image(card, use_container_width=True)
            else:
                st.info("本次报告未生成改进事项卡。")
        if not os.getenv("STEPFUN_API_KEY"):
            st.caption("提示：当前未加载 StepFun 密钥，改进卡将使用本地占位图。")
