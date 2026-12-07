"""提示词中间层的 skill 运行时。

skill 包是仓库里的 Markdown（`packs/<image|video>/SKILL.md` 加 `references/*.md`），写法沿用 Agent Skills 的习惯：
主体始终装入，补充按这一次的场景、目标模型、生成方式挑着装。换写法只改 Markdown，不改代码。

- `loader`：读包、检查包齐不齐。
- `director`：判断场景和目标模型（`make_plan`），装系统提示（`system_prompt`），不调模型时直接拼提示词（`compose`），
  给写图文、写脚本的提示词提供一小段画面描述的写法（`inline_rules`、`scene_tips`）。
- `lint`：模型写出的提示词交出去之前的确定性收尾（`finish`）。

各个包的来源和许可证写在 SKILL.md 的元信息和 `THIRD_PARTY.md` 里。
"""

from .director import Plan, compose, detect_scene, dialect_of, inline_rules, make_plan, reminder, scene_tips, system_prompt, task_params
from .lint import finish
from .loader import KINDS, SCENES, Doc, Pack, SkillPackError, load_pack

__all__ = [
    "KINDS",
    "SCENES",
    "Doc",
    "Pack",
    "Plan",
    "SkillPackError",
    "compose",
    "detect_scene",
    "dialect_of",
    "finish",
    "inline_rules",
    "load_pack",
    "make_plan",
    "reminder",
    "scene_tips",
    "system_prompt",
    "task_params",
]
