"""Проверка интерфейса и текстов на механически заметные признаки генерации.

    python check.py <файл или папка> [...] [--all]

Смотрит HTML, CSS, JS, TS, JSX, TSX, Vue, Svelte и Markdown. Правила текста применяются только
к строкам с кириллицей или английскими словами из «ИИ-словаря», поэтому код почти не задевают.
Ошибки (E) возвращают код 1. Предупреждения (W) нужно разобрать: убрать или оправдать.
Список признаков и замен лежит в BLACKLIST.md.
"""

from __future__ import annotations

import re
import sys
from collections import defaultdict
from pathlib import Path

EXT = {
    ".html",
    ".htm",
    ".css",
    ".scss",
    ".js",
    ".mjs",
    ".ts",
    ".jsx",
    ".tsx",
    ".vue",
    ".svelte",
    ".md",
}
SKIP = {"node_modules", ".git", "dist", "build", ".venv", "vendor", "blacklist-dev"}
CYR = re.compile(r"[А-Яа-яЁё]")
EMOJI = re.compile(
    "[\U0001f300-\U0001faff\U00002600-\U000026ff\U00002700-\U000027bf\U0001f000-\U0001f2ff]"
)

# (код, уровень, где применять: style|text|any, регулярное выражение, что не так)
RULES = [
    (
        "builder",
        "E",
        "any",
        r"lovable\.(app|dev)|bolt\.new/badge|Created with v0|"
        r"framerusercontent|base44|\.replit\.app|Hostinger AI Builder|durable\.site",
        "след конструктора сайтов",
    ),
    (
        "indigo",
        "E",
        "style",
        r"#6366f1|#8b5cf6|#7c3aed|#a855f7|\b(indigo|violet|purple)-[1-9]00\b",
        "индиго или фиолетовый по умолчанию",
    ),
    ("gradient-text", "E", "style", r"background-clip:\s*text|bg-clip-text", "градиентный текст"),
    ("emoji", "E", "any", EMOJI.pattern, "эмодзи в интерфейсе"),
    (
        "gradient",
        "W",
        "style",
        r"(linear|radial|conic)-gradient\(|bg-gradient-to-",
        "градиент: допустим только со смыслом (штриховка пропуска, шкала)",
    ),
    ("glow", "W", "style", r"0 0 \d+px\s+(rgba?\(|#)|drop-shadow", "свечение"),
    ("uppercase", "W", "style", r"text-transform:\s*uppercase|\buppercase\b", "заглавные подписи"),
    (
        "tracking",
        "W",
        "style",
        r"letter-spacing:\s*0?\.[0-9]+em|tracking-(wide|wider|widest)",
        "разрядка",
    ),
    (
        "side-stripe",
        "W",
        "style",
        r"border-left:\s*[3-9]px\s+solid|border-l-4",
        "цветная полоса слева",
    ),
    ("transition-all", "W", "style", r"transition:\s*all|transition-all", "transition-all"),
    (
        "loop-anim",
        "W",
        "style",
        r"animation:[^;]*infinite|animate-(pulse|ping|bounce|spin)",
        "бесконечная анимация",
    ),
    (
        "hover-lift",
        "W",
        "style",
        r":hover[^{]*\{[^}]*translateY\(-|hover:-translate-y|"
        r"hover:scale",
        "подъём или увеличение при наведении",
    ),
    (
        "default-font",
        "W",
        "style",
        r"font-family:[^;]*\b(Inter|Poppins|Montserrat)\b",
        "шрифт по умолчанию",
    ),
    (
        "heavy-weight",
        "W",
        "style",
        r"font-weight:\s*(800|900)|font-(extrabold|black)\b",
        "слишком жирный вес",
    ),
    ("glass", "W", "style", r"backdrop-filter:\s*blur|backdrop-blur", "стекло"),
    ("sparkle", "E", "any", "✨", "искры"),
    ("dash", "W", "text", r"\s[—–]\s", "тире вместо запятой или нового предложения"),
    (
        "adversative",
        "W",
        "text",
        r"(?<![\w-])(но|однако|зато|хотя|а)(?![\w-])",
        "противительный союз",
    ),
    ("middot", "W", "text", r"\s·\s", "строка через средние точки"),
    ("arrow", "W", "text", r"[→⟶]", "стрелка в тексте ссылки или кнопки"),
    (
        "enumeration",
        "W",
        "text",
        r"(?:[А-Яа-яЁё][\w-]*,\s+){3,}[А-Яа-яЁё][\w-]*",
        "длинное перечисление однородных членов",
    ),
    ("colon", "W", "text", r"[А-Яа-яЁё»)]:\s", "двоеточие"),
    ("exclaim", "W", "text", r"[А-Яа-яЁё]!+", "восклицание"),
    (
        "not-just",
        "W",
        "text",
        r"не (просто|только) [^,.]{1,40}, (а|но)\b|не [^,.]{1,30}, а ",
        "конструкция «не X, а Y»",
    ),
    (
        "stamp",
        "E",
        "text",
        r"играет ключев|важно отметить|стоит отметить|стоит подчеркнуть|"
        r"в современном мире|в эпоху|неотъемлем|уникальн|революцион|бесшовн|инновацион|"
        r"раскройте|откройте для себя|новый уровень|широкий спектр|комплексный подход|"
        r"подводя итог|в заключение|надеюсь, это поможет|как языковая модель",
        "штамп генерации или пафос",
    ),
    (
        "officialese",
        "W",
        "text",
        r"\bосуществля|\bпроизводится\b|\bв целях\b|\bданн(ый|ая|ое|ые)\b|"
        r"\bпосредством\b|\bв рамках\b",
        "канцелярит",
    ),
    (
        "ai-vocab",
        "W",
        "any",
        r"(?i)\b(delve|tapestry|testament|seamless(ly)?|leverage|unlock|"
        r"elevate|supercharge|revolutioni[sz]e|showcase|vibrant|pivotal|realm)\b",
        "слово из «ИИ-словаря»",
    ),
    ("utm", "E", "any", r"utm_source=(chatgpt|openai|claude)", "ссылка из чата с моделью"),
]


def files(paths):
    for p in map(Path, paths):
        if p.is_file():
            yield p
        else:
            for f in p.rglob("*"):
                if f.suffix in EXT and not (set(f.parts) & SKIP):
                    yield f


def main(argv):
    show_all = "--all" in argv
    targets = [a for a in argv if not a.startswith("--")] or ["."]
    found = defaultdict(list)
    for f in files(targets):
        style = f.suffix in {
            ".css",
            ".scss",
            ".html",
            ".htm",
            ".js",
            ".mjs",
            ".ts",
            ".jsx",
            ".tsx",
            ".vue",
            ".svelte",
        }
        for n, line in enumerate(f.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            stripped = line.strip()
            # комментарии в коде пользователь не видит: правила текста их пропускают
            comment = f.suffix != ".md" and stripped.startswith(("//", "/*", "*", "#", "<!--"))
            has_text = bool(CYR.search(line)) and not comment
            for code, level, where, rx, why in RULES:
                if where == "style" and not style:
                    continue
                if where == "text" and not has_text:
                    continue
                for m in re.finditer(rx, line):
                    found[(level, code, why)].append(f"{f}:{n}: {m.group(0)[:40]!r}")
    errors = 0
    for (level, code, why), hits in sorted(found.items()):
        errors += level == "E"
        print(f"{level} {code:15} {len(hits):4}  {why}")
        for h in hits[: (None if show_all else 3)]:
            print(f"      {h}")
    if not found:
        print("Признаков не найдено.")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
