"""提示詞組裝、風格與角色目錄載入，以及與影片製作工坊相容的口白分頁解析器。"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

CATALOG_PATH = Path(__file__).resolve().parent / "catalog_data.json"
DEFAULT_MASCOT_STYLE = "2.5D 3D Isometric 立體卡片去背風"

NARRATION_TONE_OPTIONS = [
    "專業嚴謹、邏輯清晰、用語精確",
    "親切自然、淺顯易懂、像對同事分享",
    "活潑生動、節奏明快、具故事感",
    "沉穩權威、重點明確、適合高階簡報",
]

NARRATION_LENGTH_OPTIONS = [
    "50-150字 (精簡明快)",
    "50-300字 (結構適中)",
    "250-450字 (深入詳解)",
]

NARRATION_SPEAKER_OPTIONS = [
    "技術專家 (工程師/科學家)",
    "資深顧問 (策略/管理視角)",
    "專業講師 (教學引導風格)",
    "節目主持人 (親切訪談風格)",
]

_HEADER_PATTERN = re.compile(
    r"[【\[（(]第\s*([一二三四五六七八九十\d]+)\s*頁(?:\s*[:：]\s*([^】\]）)\n]+))?[】\]）)]"
)


@lru_cache(maxsize=1)
def _load_raw_catalog() -> dict[str, Any]:
    return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))


def _get_mascot_preset(key: str) -> dict[str, str] | None:
    """同時相容 MASCOT_PRESETS（前 7 角）與 MASCOT_CATALOG（後 6 角）。"""
    raw = _load_raw_catalog()
    preset = raw["MASCOT_PRESETS"].get(key)
    if preset:
        return preset
    for item in raw["MASCOT_CATALOG"]:
        if item[0] == key:
            snippet = item[4] if len(item) > 4 else item[2]
            return {
                "name": item[2],
                "roleText": f"{item[2]}（{item[3]}）",
                "promptSnippet": snippet,
            }
    return None


def get_catalog() -> dict[str, Any]:
    """回傳前端與 API 所需的完整風格、角色、畫風與口白選項清單。"""
    raw = _load_raw_catalog()
    styles = []
    for key, item in raw["DESIGN_STYLES"].items():
        styles.append(
            {
                "key": key,
                "name": item.get("name", key),
                "icon": item.get("icon", ""),
                "tag": item.get("tag", ""),
                "desc": item.get("desc", ""),
                "color_scheme": item.get("color_scheme", {}),
            }
        )

    mascots = []
    for item in raw["MASCOT_CATALOG"]:
        key, icon, label, category = item[0], item[1], item[2], item[3]
        preset = _get_mascot_preset(key) or {}
        mascots.append(
            {
                "key": key,
                "icon": icon,
                "label": label,
                "name": label,
                "role_text": preset.get("roleText", ""),
                "category": category,
                "preview_url": f"/static/assets/mascots/{key}.png",
            }
        )

    return {
        "styles": styles,
        "mascots": mascots,
        "mascot_styles": list(raw["MASCOT_STYLE_DETAILS"].keys()),
        "narration_tones": NARRATION_TONE_OPTIONS,
        "narration_lengths": NARRATION_LENGTH_OPTIONS,
        "narration_speakers": NARRATION_SPEAKER_OPTIONS,
    }


def build_mascot_image_prompt(
    key_a: str,
    style: str = DEFAULT_MASCOT_STYLE,
    key_b: str | None = None,
) -> str:
    """組裝單主角或雙主角的角色定裝生圖提示詞。"""
    raw = _load_raw_catalog()
    style_details = raw["MASCOT_STYLE_DETAILS"]

    a = _get_mascot_preset(key_a)
    b = _get_mascot_preset(key_b) if key_b and key_b != "none" else None
    if not a or (key_b and key_b != "none" and not b):
        raise ValueError("請選擇有效的角色代碼。")

    drawing_style = style_details.get(style) or style_details[DEFAULT_MASCOT_STYLE]
    has_engineer = key_a in ("male_engineer", "female_engineer") or (
        key_b in ("male_engineer", "female_engineer")
    )

    if b:
        characters = (
            f"Character A, left: {a['promptSnippet']}.\n"
            f"Character B, right: {b['promptSnippet']}."
        )
        composition = (
            "Landscape 3:2 composition. Exactly two characters, A on the left and B on the right, "
            "at matching visual scale. Leave a clear gap between their silhouettes; no overlap or "
            "shared accessories. Both face slightly toward the center while keeping their faces visible."
        )
        continuity = (
            "These are two instances of the same role: give A a small round teal badge and B a small "
            "round amber badge, both without lettering."
            if key_a == key_b
            else "Keep each character's specified outfit, colors, facial features and accessories separate."
        )
    else:
        characters = f"Character: {a['promptSnippet']}."
        composition = (
            "Portrait 4:5 composition. Exactly one character centered in the image, front three-quarter "
            "view, looking toward the viewer. A relaxed welcoming pose."
        )
        continuity = (
            "Keep facial features, hairstyle, outfit, color palette, body proportions and signature "
            "prop fixed in future images; only change pose and expression."
        )

    avoid_extra = (
        " For the CPC helmet patch, reproduce the exact logo only when an official logo reference is supplied; "
        "otherwise leave the patch blank for later placement."
        if has_engineer
        else " No lettering or invented logos."
    )

    return (
        "TASK\n"
        "Create a polished presentation mascot reference image to reuse as a visual identity anchor.\n\n"
        f"CHARACTER IDENTITY\n{characters}\n\n"
        f"DRAWING STYLE\n{drawing_style['snippet']}.\n\n"
        f"COMPOSITION & POSE\n{composition} Show the entire body with at least 10% clear margin.\n\n"
        "BACKGROUND & FINISH\n"
        "Pure white background, no environment, border or decorative scenery. Clean edges.\n\n"
        f"IDENTITY CONTINUITY\n{continuity}\n\n"
        f"AVOID\nExtra characters, duplicate faces, speech bubbles, captions, watermarks.{avoid_extra}"
    )


def build_global_ppt_prompt(
    style_key: str = "auto_detect",
    mascot_mode: str = "none",
    mascot_a: str | None = None,
    mascot_b: str | None = None,
    mascot_style: str = DEFAULT_MASCOT_STYLE,
) -> str:
    """組裝全域簡報 YAML 規劃提示詞。"""
    raw = _load_raw_catalog()
    design_style = raw["DESIGN_STYLES"].get(style_key)

    info_a = _get_mascot_preset(mascot_a) if mascot_mode in ("single", "dual") and mascot_a else None
    info_b = _get_mascot_preset(mascot_b) if mascot_mode == "dual" and mascot_b else None
    has_mascot = info_a is not None
    is_dual = info_a is not None and info_b is not None

    mascot_directive = ""
    mascot_rule = ""
    if is_dual and info_a and info_b:
        mascot_directive = (
            "\n  mascot_anchors:\n"
            f'    primary_host: "{info_a["name"]} (主講/主持人)"\n'
            f'    co_host: "{info_b["name"]} (解答/協同者)"\n'
            f'    primary_appearance: "{info_a["promptSnippet"]}"\n'
            f'    co_host_appearance: "{info_b["promptSnippet"]}"\n'
            '    continuity: "各頁維持兩位角色各自的臉部、服裝、配色與比例一致；不得遮擋標題、數據與圖表"\n'
            f'    style: "{mascot_style}"'
        )
        mascot_rule = (
            f"\n- 【雙主角構圖規範】：依各頁主題自動切換「左右對位（{info_a['name']} 左下、{info_b['name']} 右下）」"
            "與「主次輔助構圖」，嚴禁對話氣泡與漫畫框。"
        )
    elif has_mascot and info_a:
        mascot_directive = (
            "\n  mascot_anchor:\n"
            f'    character_description: "{info_a["roleText"]}"\n'
            f'    appearance: "{info_a["promptSnippet"]}"\n'
            '    continuity: "各頁維持角色臉部、服裝、配色與比例一致；不得遮擋標題、數據與圖表"\n'
            f'    style: "{mascot_style}"'
        )
        mascot_rule = (
            f"\n- 【吉祥物貫穿規範】：每頁 visual_description 安排主角（{info_a['name']}）展現切合主題的互動姿態。"
        )

    if design_style:
        cs = design_style.get("color_scheme", {})
        header = (
            f"📌 【當前套用之視覺 DNA】：{design_style.get('icon', '')} {design_style['name']} "
            f"(背景色: {cs.get('bg', '')} | 強調色: {cs.get('accent', '')})\n\n"
        )
        global_spec = f"{design_style['presetYaml']}{mascot_directive}"
    else:
        header = ""
        global_spec = (
            "global_design_specification:\n"
            '  atmosphere: ["明亮專業", "極簡俐落", "高可讀性"]'
            f"{mascot_directive}"
        )

    mascot_hint = "，包含吉祥物主角互動姿態" if has_mascot else ""
    return (
        f"{header}你是一位頂尖的簡報架構師 (Presentation Architect)。請深入分析目前筆記本中的所有來源文件，"
        "並僅以 YAML 格式輸出完整的簡報架構（建議 12 至 30 頁，不可包含非 YAML 說明文字）。\n\n"
        "【核心準則】\n"
        "- 每個核心論點規劃為 1 頁，單頁最多 3 個重點，generation_prompt 須具體描述版面與內容（50-80 字以上）。"
        f"{mascot_rule}\n"
        "- 移除來源項目編號，不可出現字體名稱。\n\n"
        f"{global_spec}\n\n"
        "slide_planning:\n"
        "  - page: 1\n"
        '    type: "頁面功能 (如：封面、對比頁)"\n'
        '    layout_style: "佈局風格"\n'
        f'    visual_description: "畫面視覺與配色描述 (30字內{mascot_hint})"\n'
        "    content:\n"
        '      title: "頁面大標題"\n'
        '      subtitle: "副標題"\n'
        '      generation_prompt: "詳細投影片版面與文字生成指令"\n'
    )


def build_narration_prompt(
    topic: str = "未設定簡報主題",
    speaker: str = NARRATION_SPEAKER_OPTIONS[0],
    tone: str = NARRATION_TONE_OPTIONS[0],
    length: str = NARRATION_LENGTH_OPTIONS[1],
    speech_mode: str = "single",
) -> str:
    """組裝與影片製作工坊 parse_and_save_narration 100% 相容的口白提示詞。"""
    topic_clean = topic.strip() or "未設定簡報主題"
    if speech_mode == "dialogue":
        return (
            f"你是一位簡報講解專家與雙人對談配音導演。請僅依據勾選的最終簡報 PDF，針對主題「{topic_clean}」"
            "產出逐頁雙人對談口白腳本（繁體中文台灣用語）。\n\n"
            f"- 對談調性：{tone}\n"
            f"- 單頁字數：{length}\n"
            "- 分頁標題強制格式：【第 X 頁：該頁標題】（此標頭僅供系統切分，口白開頭不可唸出第幾頁）\n"
            "- 每頁須包含 2 至 4 回合交替對白，角色發言開頭固定使用「A: 」與「B: 」。\n"
            "- 嚴禁使用星號 *、引號（「」『』\"\"）、書名號《》或括號 ()[]{}，以免影響 TTS 語音合成。\n"
        )

    return (
        f"你是一位簡報講解專家與口白配音導演。請僅依據勾選的最終簡報 PDF，針對主題「{topic_clean}」"
        "產出逐頁講解口白腳本（繁體中文台灣用語）。\n\n"
        f"- 講者身份：{speaker}\n"
        f"- 口語調性：{tone}\n"
        f"- 單頁字數：{length}\n"
        "- 分頁標題強制格式：【第 X 頁：該頁標題】該頁口白內容（從第 1 頁依序至最後一頁，口白內文不可唸出第幾頁）\n"
        "- 每頁結尾自然銜接下一頁主題，嚴禁加上轉場註記。\n"
        "- 嚴禁使用星號 *、引號（「」『』\"\"）、書名號《》或括號 ()[]{}，以免影響 TTS 語音合成。\n"
    )


def _chinese_to_int(ch_str: str) -> int:
    mapping = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
    if ch_str.isdigit():
        return int(ch_str)
    if len(ch_str) == 1:
        return mapping.get(ch_str, 1)
    if len(ch_str) == 2 and ch_str[0] == "十":
        return 10 + mapping.get(ch_str[1], 0)
    if len(ch_str) == 2 and ch_str[1] == "十":
        return mapping.get(ch_str[0], 1) * 10
    if len(ch_str) == 3 and ch_str[1] == "十":
        return mapping.get(ch_str[0], 1) * 10 + mapping.get(ch_str[2], 0)
    return 1


def parse_narration_pages(text: str) -> list[dict[str, Any]]:
    """解析口白文字為逐頁清單，對齊影片製作工坊的【第 X 頁：標題】規則。"""
    matches = list(_HEADER_PATTERN.finditer(text))
    pages: list[dict[str, Any]] = []
    for idx, match in enumerate(matches):
        page_num = _chinese_to_int(match.group(1))
        title = (match.group(2) or "").strip()
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        pages.append({"page": page_num, "title": title, "text": body})
    return pages
