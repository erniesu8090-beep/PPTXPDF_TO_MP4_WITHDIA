"""Text-preserving YAML splitter ported 1:1 from NBLM簡報輔助工具/yaml-splitter.js."""

from __future__ import annotations

import re
from typing import Any

_CODE_FENCE_START = re.compile(r"^```(?:yaml|yml)?\s*\r?\n", re.IGNORECASE)
_CODE_FENCE_END = re.compile(r"\r?\n```\s*$")
_SLIDE_PLANNING_RE = re.compile(r"^slide_planning:\s*(?:#.*)?$")
_PAGE_ITEM_RE = re.compile(r"^( *)-\s+page:\s*(\d+)\s*(?:#.*)?$")


def split_yaml(source: str, limit: int = 10) -> list[dict[str, Any]]:
    """將簡報規劃 YAML 依每組上限切割，第 2 組起自動帶入第 1 頁風格錨點與上一組最後一頁銜接參考。"""
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 3:
        raise ValueError("每組頁數必須是至少 3 的整數。")

    text = _CODE_FENCE_START.sub("", source.strip())
    text = _CODE_FENCE_END.sub("", text)
    lines = re.split(r"\r?\n", text)

    planning_idx = next(
        (idx for idx, line in enumerate(lines) if _SLIDE_PLANNING_RE.match(line)),
        -1,
    )
    if planning_idx < 0:
        raise ValueError("找不到頂層 slide_planning: 欄位，請確認 YAML 格式。")

    global_lines = lines[:planning_idx]
    pages: list[dict[str, Any]] = []
    seen_nums: set[int] = set()
    indent: int | None = None

    for line in lines[planning_idx + 1 :]:
        match = _PAGE_ITEM_RE.match(line)
        if indent is None and match:
            indent = len(match.group(1))

        if match and len(match.group(1)) == indent:
            num = int(match.group(2))
            if num < 1 or num in seen_nums:
                raise ValueError("頁碼必須為不重複的正整數。")
            seen_nums.add(num)
            pages.append({"num": num, "lines": [line]})
        elif not line.strip() or line.lstrip().startswith("#"):
            if pages:
                pages[-1]["lines"].append(line)
        else:
            depth = len(line) - len(line.lstrip())
            if not pages or indent is None or depth <= indent:
                raise ValueError(
                    "slide_planning 請使用相同縮排的 - page: 數字清單；其後不支援其他頂層欄位。"
                )
            pages[-1]["lines"].append(line)

    if not pages:
        raise ValueError("找不到投影片頁面，請使用 - page: 數字格式。")

    parts: list[dict[str, Any]] = []
    cursor = 0
    while cursor < len(pages):
        part_num = len(parts) + 1
        step = limit if part_num == 1 else limit - 2
        fresh = pages[cursor : cursor + step]
        if part_num == 1:
            selected = fresh
            duplicate_indices: list[int] = []
        else:
            selected = [pages[0], pages[cursor - 1], *fresh]
            duplicate_indices = [0, 1]
        cursor += len(fresh)

        body_lines: list[str] = []
        for idx, page in enumerate(selected):
            if part_num > 1 and idx == 0:
                body_lines.append("  # 風格錨點：合併時刪除此重複頁")
            elif part_num > 1 and idx == 1:
                body_lines.append("  # 銜接緩衝：合併時刪除此重複頁")
            body_lines.extend(page["lines"])

        footer = "# 所有分段已完成。" if cursor == len(pages) else "# 請繼續生成下一組分段。"
        yaml_text = "\n".join([*global_lines, "slide_planning:", *body_lines, footer]) + "\n"
        page_numbers = [p["num"] for p in selected]

        parts.append(
            {
                "part_num": part_num,
                "page_range": f"第 {'、'.join(str(n) for n in page_numbers)} 頁",
                "page_numbers": page_numbers,
                "duplicate_indices": duplicate_indices,
                "yaml": yaml_text,
            }
        )

    return parts
