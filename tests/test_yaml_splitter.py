"""YAML 分段模組單元測試（涵蓋正常分段、重複錨點標記、code fence、CRLF 與錯誤案例）。"""

import pytest

from src.core.yaml_splitter import split_yaml


def _make_yaml(num_pages: int, *, crlf: bool = False, fenced: bool = False) -> str:
    lines = [
        "global_design_specification:",
        '  atmosphere: ["明亮專業"]',
        "slide_planning:",
    ]
    for i in range(1, num_pages + 1):
        lines.append(f"  - page: {i}")
        lines.append(f'    title: "第 {i} 頁"')
    sep = "\r\n" if crlf else "\n"
    body = sep.join(lines)
    if fenced:
        return f"```yaml{sep}{body}{sep}```"
    return body


def test_split_yaml_single_part() -> None:
    parts = split_yaml(_make_yaml(5), limit=10)
    assert len(parts) == 1
    assert parts[0]["part_num"] == 1
    assert parts[0]["page_numbers"] == [1, 2, 3, 4, 5]
    assert parts[0]["duplicate_indices"] == []
    assert "# 所有分段已完成。" in parts[0]["yaml"]


def test_split_yaml_multiple_parts_with_anchors() -> None:
    parts = split_yaml(_make_yaml(12, crlf=True, fenced=True), limit=5)
    assert len(parts) == 4
    assert parts[0]["page_numbers"] == [1, 2, 3, 4, 5]
    assert parts[0]["duplicate_indices"] == []
    assert parts[1]["page_numbers"] == [1, 5, 6, 7, 8]
    assert parts[1]["duplicate_indices"] == [0, 1]
    assert "風格錨點" in parts[1]["yaml"]
    assert "銜接緩衝" in parts[1]["yaml"]
    assert parts[-1]["page_numbers"] == [1, 11, 12]


@pytest.mark.parametrize("bad_limit", [0, 1, 2, True])
def test_split_yaml_invalid_limit(bad_limit: int) -> None:
    with pytest.raises(ValueError, match="至少 3"):
        split_yaml(_make_yaml(3), limit=bad_limit)


def test_split_yaml_missing_slide_planning() -> None:
    with pytest.raises(ValueError, match="slide_planning"):
        split_yaml("global_design_specification:\n  a: 1\n", limit=5)


def test_split_yaml_duplicate_page_number() -> None:
    bad = "slide_planning:\n  - page: 1\n    t: a\n  - page: 1\n    t: b\n"
    with pytest.raises(ValueError, match="不重複的正整數"):
        split_yaml(bad, limit=5)
