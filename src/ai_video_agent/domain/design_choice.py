"""设计选择的协议、白名单校验与默认值合并。"""

from collections import OrderedDict
from pathlib import Path
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DESIGN_PATH = PROJECT_ROOT / "data" / "default-design.md"
COLOR_PATTERN = re.compile(r"^#[0-9A-Fa-f]{6}$")
FIELD_PATTERN = re.compile(r"^-\s+([a-z_]+):\s*(.+)$")

# aspect_ratio 和 fps 是视频管线的技术约束，不允许自定义答案修改。
ALLOWED_OVERRIDES: dict[str, set[str]] = {
    "Canvas": {"safe_area"},
    "Colors": {"background", "primary", "text", "muted"},
    "Typography": {"title", "body", "emphasis"},
    "Motion": {"transition", "allowed_shapes", "subtitle"},
}


class DesignChoiceResponse(BaseModel):
    """恢复 interrupt 时允许提交的稳定答案。"""

    model_config = ConfigDict(extra="forbid")

    design_source: Literal["default", "custom"]
    design_markdown: str | None = Field(default=None, max_length=4_000)

    @model_validator(mode="after")
    def validate_source_and_markdown(self):
        markdown = (self.design_markdown or "").strip()
        if self.design_source == "default":
            if markdown:
                raise ValueError("默认设计不接受 design_markdown")
            self.design_markdown = None
            return self

        if not markdown:
            raise ValueError("自定义设计必须提供 design_markdown")
        parse_design_markdown(markdown, custom=True)
        self.design_markdown = markdown
        return self


def parse_design_markdown(
    markdown: str,
    *,
    custom: bool,
) -> OrderedDict[str, OrderedDict[str, str]]:
    """解析受控 Markdown；自定义内容只允许白名单字段。"""

    sections: OrderedDict[str, OrderedDict[str, str]] = OrderedDict()
    current_section: str | None = None

    for line_number, raw_line in enumerate(markdown.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("# "):
            continue
        if line.startswith("## "):
            current_section = line[3:].strip()
            if current_section not in ALLOWED_OVERRIDES:
                raise ValueError(f"第 {line_number} 行包含非法分组：{current_section}")
            if current_section in sections:
                raise ValueError(f"分组重复：{current_section}")
            sections[current_section] = OrderedDict()
            continue

        match = FIELD_PATTERN.fullmatch(line)
        if not current_section or not match:
            raise ValueError(f"第 {line_number} 行格式错误，应为 - field: value")

        field, value = match.groups()
        if custom and field not in ALLOWED_OVERRIDES[current_section]:
            raise ValueError(f"不允许修改字段：{current_section}.{field}")
        if field in sections[current_section]:
            raise ValueError(f"字段重复：{current_section}.{field}")
        if len(value) > 200:
            raise ValueError(f"字段过长：{current_section}.{field}")
        if current_section == "Colors" and not COLOR_PATTERN.fullmatch(value):
            raise ValueError(f"颜色必须是 6 位十六进制值：{field}")
        sections[current_section][field] = value

    field_count = sum(len(fields) for fields in sections.values())
    if custom and field_count == 0:
        raise ValueError("自定义设计至少要覆盖一个允许字段")
    return sections


def render_design_markdown(
    sections: OrderedDict[str, OrderedDict[str, str]],
) -> str:
    """把完整设计输出为稳定 Markdown。"""

    lines = ["# Video Design", ""]
    for section, fields in sections.items():
        lines.append(f"## {section}")
        lines.extend(f"- {field}: {value}" for field, value in fields.items())
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def resolve_design(choice: DesignChoiceResponse) -> str:
    """读取不可变默认值，并用合法的部分自定义字段覆盖。"""

    default_markdown = DEFAULT_DESIGN_PATH.read_text(encoding="utf-8")
    default_sections = parse_design_markdown(default_markdown, custom=False)
    if choice.design_source == "default":
        return render_design_markdown(default_sections)

    overrides = parse_design_markdown(choice.design_markdown or "", custom=True)
    for section, fields in overrides.items():
        for field, value in fields.items():
            default_sections[section][field] = value
    return render_design_markdown(default_sections)
