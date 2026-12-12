"""提示詞組裝、目錄載入與口白分頁解析單元測試。"""

from src.core.prompts import (
    build_global_ppt_prompt,
    build_mascot_image_prompt,
    build_narration_prompt,
    get_catalog,
    parse_narration_pages,
)


def test_catalog_loaded_complete() -> None:
    catalog = get_catalog()
    assert len(catalog["styles"]) == 17
    assert len(catalog["mascots"]) == 14
    assert catalog["mascots"][0]["key"] == "cpc_oli"
    assert len(catalog["mascot_styles"]) == 4
    assert all(m["preview_url"].endswith(f"/{m['key']}.png") for m in catalog["mascots"])
    # 確認後 6 種角色（如 researcher、owl_guide）也能正確組裝提示詞
    res_prompt = build_global_ppt_prompt(mascot_mode="dual", mascot_a="researcher", mascot_b="owl_guide")
    assert "科學研究員" in res_prompt and "智慧貓頭鷹" in res_prompt


def test_build_global_ppt_prompt_single_and_dual() -> None:
    single = build_global_ppt_prompt(
        style_key="auto_detect",
        mascot_mode="single",
        mascot_a="male_engineer",
    )
    assert "mascot_anchor:" in single
    assert "slide_planning:" in single

    dual = build_global_ppt_prompt(
        style_key="auto_detect",
        mascot_mode="dual",
        mascot_a="male_engineer",
        mascot_b="female_engineer",
    )
    assert "mascot_anchors:" in dual
    assert "雙主角構圖規範" in dual


def test_build_mascot_image_prompt() -> None:
    prompt = build_mascot_image_prompt("male_engineer", key_b="female_engineer")
    assert "Landscape 3:2" in prompt
    assert "Character A, left:" in prompt
    assert "Character B, right:" in prompt


def test_narration_prompt_and_parser() -> None:
    prompt = build_narration_prompt(topic="測試主題", speech_mode="single")
    assert "【第 X 頁：該頁標題】" in prompt

    sample = (
        "【第 1 頁：開場】歡迎收看今天的簡報。\n"
        "【第 2 頁：核心架構】我們將流程濃縮為兩個檢查點。\n"
        "【第三頁：結尾】感謝聆聽。"
    )
    pages = parse_narration_pages(sample)
    assert len(pages) == 3
    assert pages[0]["page"] == 1
    assert pages[0]["title"] == "開場"
    assert pages[2]["page"] == 3
    assert "感謝聆聽" in pages[2]["text"]
