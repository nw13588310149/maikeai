"""读 skill 包：`packs/<kind>/SKILL.md` 是始终装入的主体，`references/*.md` 是按场景挑着装的补充。

每个文件开头是一段元信息（两行 `---` 之间，一行一个 `键: 值`，以空白开头的行接在上一个键后面），后面是正文。
正文原样进系统提示；元信息只给程序用（标题、版本、来源、不调模型时拼句子用的短语）。
包在第一次用到时读一遍并检查齐不齐，之后一直用内存里的那份；缺文件、缺字段直接报错，不带着半个包上线。
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

PACK_ROOT = Path(__file__).resolve().parent / "packs"
KINDS = ("image", "video")
SCENES = ("food", "service", "people", "store", "product", "generic")
# 每个包都得有的补充文件；场景文件还要带 fallback（不调模型时拼句子用）
_REQUIRED = ("dialect-generic", "inline", *(f"scene-{scene}" for scene in SCENES))
_SKILL_KEYS = ("name", "title", "version", "kind", "sources")


class SkillPackError(RuntimeError):
    """skill 包不完整或写错了。"""


@dataclass(frozen=True)
class Doc:
    """包里的一个 Markdown 文件。"""

    name: str
    meta: Mapping[str, str]
    body: str

    def get(self, key: str) -> str:
        return self.meta.get(key, "")

    @property
    def tips(self) -> str:
        """正文去掉开头的标题行：嵌进别的提示词里时只要下面的要点。"""
        lines = self.body.split("\n")
        while lines and (not lines[0].strip() or lines[0].startswith("#")):
            lines.pop(0)
        return "\n".join(lines).strip()


@dataclass(frozen=True)
class Pack:
    kind: str
    skill: Doc
    refs: Mapping[str, Doc]

    def ref(self, name: str) -> Doc | None:
        return self.refs.get(name)

    def scene(self, scene: str) -> Doc:
        return self.refs.get(f"scene-{scene}") or self.refs["scene-generic"]


def parse(text: str, name: str) -> Doc:
    """把一个文件拆成元信息和正文。没有元信息段的文件，元信息为空。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    meta: dict[str, str] = {}
    if text.startswith("---\n"):
        head, sep, text = text[4:].partition("\n---\n")
        if not sep:
            raise SkillPackError(f"{name}：元信息段没有结束的 ---")
        key = ""
        for line in head.split("\n"):
            if not line.strip():
                continue
            if line[0] in " \t":
                if not key:
                    raise SkillPackError(f"{name}：元信息的第一行不能缩进")
                meta[key] = f"{meta[key]} {line.strip()}".strip()
                continue
            key, colon, value = line.partition(":")
            key = key.strip()
            if not colon or not key:
                raise SkillPackError(f"{name}：元信息里有一行不是「键: 值」：{line[:40]}")
            meta[key] = value.strip()
    body = text.strip()
    if not body:
        raise SkillPackError(f"{name}：正文是空的")
    return Doc(name=name, meta=MappingProxyType(meta), body=body)


@lru_cache(maxsize=None)
def load_pack(kind: str) -> Pack:
    """读出一个包并检查：主体的元信息齐全、kind 对得上，必需的补充文件都在，场景都带 fallback。"""
    if kind not in KINDS:
        raise SkillPackError(f"没有这一类的 skill 包：{kind}")
    root = PACK_ROOT / kind
    skill_path = root / "SKILL.md"
    if not skill_path.is_file():
        raise SkillPackError(f"找不到 {skill_path}")
    skill = parse(skill_path.read_text(encoding="utf-8"), f"{kind}/SKILL.md")
    missing = [key for key in _SKILL_KEYS if not skill.get(key)]
    if missing:
        raise SkillPackError(f"{kind}/SKILL.md 的元信息缺少：{'、'.join(missing)}")
    if skill.get("kind") != kind:
        raise SkillPackError(f"{kind}/SKILL.md 的 kind 写成了 {skill.get('kind')}")
    refs: dict[str, Doc] = {}
    for path in sorted((root / "references").glob("*.md")):
        refs[path.stem] = parse(path.read_text(encoding="utf-8"), f"{kind}/references/{path.name}")
    lost = [name for name in _REQUIRED if name not in refs]
    if lost:
        raise SkillPackError(f"{kind} 包缺少补充文件：{'、'.join(lost)}")
    for scene in SCENES:
        if not refs[f"scene-{scene}"].get("fallback"):
            raise SkillPackError(f"{kind}/references/scene-{scene}.md 的元信息缺少 fallback")
    return Pack(kind=kind, skill=skill, refs=MappingProxyType(refs))
