import base64
import json
import mimetypes
import os
import re
import struct
import zlib
from pathlib import Path
from urllib.request import urlopen

from dotenv import load_dotenv
from openai import OpenAI
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps


load_dotenv(Path(__file__).with_name(".env"))

OMNI_URL = os.getenv("OMNI_URL", "http://localhost:30700/v1")
OMNI_MODEL = os.getenv("OMNI_MODEL", "omni")
STEP_PLAN_BASE_URL = os.getenv(
    "STEP_PLAN_BASE_URL",
    "https://api.stepfun.com/step_plan/v1",
)
STEP_IMAGE_MODEL = os.getenv("STEP_IMAGE_MODEL", "step-image-edit-2")
STEPFUN_API_KEY = os.getenv("STEPFUN_API_KEY")


MOCK_SUMMARY = {
    "intercepts": [
        {
            "timestamp": "19:30",
            "dish_name": "东坡肉",
            "score": 6.8,
            "reason": "盘边有油渍",
            "image_path": "mock_fail_dongpo.jpg",
        }
    ]
}


def _image_to_data_url(image_path: str) -> str:
    path = Path(image_path)
    mime_type = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    b64 = base64.b64encode(path.read_bytes()).decode("utf-8")
    return f"data:{mime_type};base64,{b64}"


def _mock_improvement_item(item: dict, note: str) -> dict:
    return {
        "timestamp": item.get("timestamp", ""),
        "dish_name": item.get("dish_name", ""),
        "score": float(item.get("score", 0.0)),
        "reason": item.get("reason", ""),
        "image_path": item.get("image_path", ""),
        "analysis": note,
    }


def _clean_model_text(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    if "</think>" in text:
        text = text.rsplit("</think>", 1)[-1].strip()
    return text.replace("溅溅", "飞溅").strip()


def _analysis_fallback(item: dict) -> str:
    text = f"{item.get('dish_name', '')} {item.get('reason', '')}"
    if "锅沿" in text or "砂锅" in text:
        return "擦净锅沿汤渍\n复核砂锅边缘\n出餐前再检查"
    if "鱼" in text or "散碎" in text:
        return "保持鱼身完整\n集中铺好葱姜\n擦净盘边汤渍"
    if "黄瓜" in text or "切块" in text:
        return "黄瓜切段整齐\n蒜末均匀分布\n擦净盘边酱汁"
    if "西兰花" in text or "焦" in text:
        return "保持西兰花翠绿\n按圆形摆盘\n擦净盘边酱汁"
    if "东坡肉" in text or "肉块" in text:
        return "肉块保持方正\n补齐绿色围边\n擦净盘边油渍"
    return "擦净盘边油渍\n对照标准摆盘\n出餐前再检查"


def _usable_intercept(item: dict) -> bool:
    reason = str(item.get("reason", ""))
    image_path = str(item.get("image_path", ""))
    if not image_path or not Path(image_path).exists():
        return False
    if "解析失败" in reason or "Analyze" in reason or len(reason) > 160:
        return False
    return True


def analyze_intercepts_with_omni(summary: dict) -> list:
    improvement_items = []
    client = OpenAI(base_url=OMNI_URL, api_key="dummy")
    intercepts = [item for item in summary.get("intercepts", []) if _usable_intercept(item)]
    if not intercepts:
        intercepts = list(summary.get("intercepts", []))
    intercepts.sort(key=lambda item: float(item.get("score", 0.0) or 0.0))
    selected = []
    seen_dishes = set()
    for item in intercepts:
        dish = item.get("dish_name", "")
        if dish in seen_dishes:
            continue
        selected.append(item)
        seen_dishes.add(dish)
        if len(selected) >= 3:
            break
    selected = selected or intercepts[:3]

    for item in selected:
        image_path = item.get("image_path", "")
        if not image_path or not Path(image_path).exists():
            improvement_items.append(
                _mock_improvement_item(
                    item,
                    "图片不存在，使用 mock 分析：盘边需要保持干净，主料摆放更规整，出餐前补充标准围边并复查。",
                )
            )
            continue

        prompt = f"""你是一位严苛的高端中餐后厨品控主管。

请根据这张不合格菜品图片和拦截原因，输出中文整改要点。

菜品：{item.get("dish_name", "")}
拦截时间：{item.get("timestamp", "")}
质检分数：{item.get("score", "")}
拦截原因：{item.get("reason", "")}

请说明：
1. 具体哪里不合格
2. 正确应该是什么样
3. 明日后厨应改进什么

要求：
- 只输出 2-3 条短句
- 每条 12 个汉字以内
- 只写后厨明日可执行动作
- 不要输出英文、Markdown、编号或分析过程"""

        try:
            resp = client.chat.completions.create(
                model=OMNI_MODEL,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {"url": _image_to_data_url(image_path)},
                            },
                            {"type": "text", "text": prompt},
                        ],
                    }
                ],
                temperature=0,
                max_tokens=500,
            )
            analysis = _clean_model_text(resp.choices[0].message.content)
            if (
                not analysis
                or "Analyze" in analysis
                or "The user" in analysis
                or len(analysis) > 90
            ):
                analysis = _analysis_fallback(item)
        except Exception as exc:
            analysis = _analysis_fallback(item)

        improvement_items.append(_mock_improvement_item(item, analysis))

    return improvement_items


def build_stepfun_prompt(improvement_items: list) -> str:
    return """生成一张竖版专业后厨整改卡背景图，不要包含任何文字。
画面：干净明亮的中餐后厨、不锈钢操作台、柔和顶灯、浅色木质夹板或白色告示板居中留白。
风格：真实照片质感，干净、有秩序、适合餐饮管理看板。
要求：不要出现中文、英文、数字、标志、水印、海报文字或乱码。"""


def _build_card_items(improvement_items: list) -> list:
    text = " ".join(str(item.get("analysis", "")) for item in improvement_items)
    text += " " + " ".join(str(item.get("reason", "")) for item in improvement_items)

    items = []
    if "锅沿" in text or "砂锅" in text:
        items.append({"title": "锅沿清洁", "body": "出餐前擦净锅沿汤渍"})
    if "油" in text or "盘边" in text or "酱汁" in text or "汤汁" in text:
        items.append({"title": "盘边清洁", "body": "装盘后擦净盘边油渍"})
    if "摆" in text or "规整" in text or "肉块" in text or "切块" in text:
        items.append({"title": "摆盘复核", "body": "对照标准图调整形态"})
    if "鱼身" in text or "散碎" in text or "破碎" in text:
        items.append({"title": "主料完整", "body": "出锅装盘避免主料散碎"})
    if "围边" in text or "西兰花" in text:
        items.append({"title": "围边完整", "body": "按标准补齐绿色围边"})

    items.append({"title": "出餐复查", "body": "上桌前完成最后检查"})

    deduped = []
    seen = set()
    for item in items:
        key = item["title"]
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)

    fallback = [
        {"title": "盘边清洁", "body": "出餐前擦净盘边油渍"},
        {"title": "摆盘复核", "body": "对照标准图调整形态"},
        {"title": "出餐复查", "body": "上桌前完成最后检查"},
    ]
    deduped = deduped or fallback
    return deduped[:3]


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc" if bold else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    lines = []
    current = ""
    for char in text:
        test = current + char
        if draw.textbbox((0, 0), test, font=font)[2] <= max_width:
            current = test
        else:
            if current:
                lines.append(current)
            current = char
    if current:
        lines.append(current)
    return lines


def _compose_card(background_path: str, card_items: list, output_path: str) -> str:
    width, height = 900, 1200
    try:
        bg = Image.open(background_path).convert("RGB")
        bg = ImageOps.fit(bg, (width, height), method=Image.Resampling.LANCZOS)
    except Exception:
        bg = Image.new("RGB", (width, height), "#f4efe6")

    bg = ImageEnhance.Brightness(bg).enhance(0.9)
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    panel = (78, 104, width - 78, height - 92)
    shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.rounded_rectangle(
        (panel[0] + 10, panel[1] + 14, panel[2] + 10, panel[3] + 14),
        radius=28,
        fill=(0, 0, 0, 70),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(16))
    overlay.alpha_composite(shadow)

    draw.rounded_rectangle(panel, radius=28, fill=(255, 252, 246, 236), outline=(232, 211, 183, 255), width=3)
    draw.rectangle((panel[0] + 40, panel[1] + 78, panel[2] - 40, panel[1] + 86), fill=(177, 99, 36, 255))

    title_font = _font(58, bold=True)
    subtitle_font = _font(26)
    item_title_font = _font(34, bold=True)
    body_font = _font(30)
    small_font = _font(22)

    draw.text((panel[0] + 56, panel[1] + 112), "后厨明日改进事项卡", font=title_font, fill=(47, 35, 25, 255))
    draw.text((panel[0] + 60, panel[1] + 188), "基于今日拦截菜品自动生成", font=subtitle_font, fill=(118, 96, 78, 255))

    y = panel[1] + 270
    colors = [(179, 73, 55), (43, 124, 112), (163, 118, 38)]
    for idx, item in enumerate(card_items[:3], start=1):
        color = colors[(idx - 1) % len(colors)]
        block = (panel[0] + 54, y, panel[2] - 54, y + 190)
        draw.rounded_rectangle(block, radius=18, fill=(255, 255, 255, 245), outline=(235, 223, 207, 255), width=2)
        draw.ellipse((block[0] + 28, block[1] + 32, block[0] + 88, block[1] + 92), fill=color + (255,))
        draw.text((block[0] + 47, block[1] + 39), str(idx), font=_font(32, bold=True), fill=(255, 255, 255, 255))

        title = str(item.get("title", ""))[:10]
        body = str(item.get("body", ""))[:28]
        draw.text((block[0] + 112, block[1] + 30), title, font=item_title_font, fill=(48, 37, 28, 255))
        lines = _wrap_text(draw, body, body_font, block[2] - block[0] - 140)
        line_y = block[1] + 88
        for line in lines[:2]:
            draw.text((block[0] + 112, line_y), line, font=body_font, fill=(86, 72, 60, 255))
            line_y += 42
        y += 220

    footer = "执行要求：出餐前逐项复核，问题菜品复盘标准图"
    draw.text((panel[0] + 60, panel[3] - 84), footer, font=small_font, fill=(118, 96, 78, 255))

    result = Image.alpha_composite(bg.convert("RGBA"), overlay).convert("RGB")
    result.save(output_path, quality=94)
    return output_path


def _write_placeholder_png(output_path: str, message: str):
    width, height = 900, 520
    bg = bytes((246, 244, 238))
    raw = b"".join(b"\x00" + bg * width for _ in range(height))

    def chunk(chunk_type: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + chunk_type
            + data
            + struct.pack(">I", zlib.crc32(chunk_type + data) & 0xFFFFFFFF)
        )

    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(
            b"IHDR",
            struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0),
        )
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )
    Path(output_path).write_bytes(png)
    Path(f"{output_path}.txt").write_text(message, encoding="utf-8")


def _write_local_background(output_path: str):
    width, height = 900, 1200
    img = Image.new("RGB", (width, height), "#eee8dc")
    draw = ImageDraw.Draw(img)
    for y in range(height):
        shade = int(236 - y * 36 / height)
        draw.line((0, y, width, y), fill=(shade, max(shade - 6, 190), max(shade - 18, 170)))
    draw.rectangle((0, 0, width, 300), fill=(210, 218, 213))
    draw.rectangle((0, 300, width, 360), fill=(178, 186, 184))
    draw.rectangle((0, 780, width, height), fill=(190, 177, 158))
    draw.rectangle((80, 720, 820, 790), fill=(154, 146, 135))
    draw.rectangle((100, 650, 800, 720), fill=(205, 210, 205))
    for x in (160, 320, 540, 700):
        draw.rounded_rectangle((x, 560, x + 90, 640), radius=18, fill=(222, 224, 218), outline=(160, 160, 150))
    img = img.filter(ImageFilter.GaussianBlur(1.2))
    img.save(output_path, quality=92)


def generate_improvement_card(
    prompt: str,
    output_path: str = "improvement_card.png",
) -> str:
    card_items = _build_card_items(getattr(generate_improvement_card, "_last_items", []))
    background_path = str(Path(output_path).with_name("improvement_card_bg.png"))
    if not STEPFUN_API_KEY:
        message = (
            "未设置 STEPFUN_API_KEY，已生成本地合成改进卡。"
            "请设置环境变量后再调用 StepFun 背景图。"
        )
        _write_local_background(background_path)
        _compose_card(background_path, card_items, output_path)
        print(message)
        return output_path

    client = OpenAI(api_key=STEPFUN_API_KEY, base_url=STEP_PLAN_BASE_URL)
    image = client.images.generate(
        model=STEP_IMAGE_MODEL,
        prompt=prompt,
        response_format="b64_json",
        extra_body={
            "cfg_scale": 1.0,
            "steps": 8,
            "text_mode": False,
        },
    )

    data = image.data[0]
    if getattr(data, "b64_json", None):
        Path(background_path).write_bytes(base64.b64decode(data.b64_json))
    elif getattr(data, "url", None):
        with urlopen(data.url, timeout=60) as resp:
            Path(background_path).write_bytes(resp.read())
    else:
        raise RuntimeError("StepFun 未返回 b64_json 或 url。")

    return _compose_card(background_path, card_items, output_path)


def build_improvement_card(improvement_items: list, output_path: str = "improvement_card.png") -> str:
    generate_improvement_card._last_items = improvement_items
    return generate_improvement_card(build_stepfun_prompt(improvement_items), output_path)


if __name__ == "__main__":
    print("MOCK SUMMARY:")
    print(json.dumps(MOCK_SUMMARY, ensure_ascii=False, indent=2))

    print("\nOMNI 改进要点:")
    items = analyze_intercepts_with_omni(MOCK_SUMMARY)
    print(json.dumps(items, ensure_ascii=False, indent=2))

    print("\nSTEPFUN PROMPT:")
    stepfun_prompt = build_stepfun_prompt(items)
    print(stepfun_prompt)

    print("\n生成改进事项卡:")
    card_path = build_improvement_card(items)
    print(card_path)
