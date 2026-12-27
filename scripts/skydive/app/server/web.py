"""Serve a fixed set of console assets and two translated versions of one UI."""

import html
import json
import re
from functools import lru_cache
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web"
SCRIPTS = (
    "keyboard.js",
    "app.js",
    "preview.js",
    "commands.js",
    "connection.js",
    "receipts.js",
    "session.js",
    "hand.js",
    "dual.js",
    "controls.js",
    "shortcuts.js",
)
FILES = (
    WEB / "index.html",
    WEB / "style.css",
    *(WEB / "js" / name for name in SCRIPTS),
    WEB / "locales/en.json",
    WEB / "locales/zh.json",
)
STATIC = {"/style.css": WEB / "style.css", **{"/" + name: WEB / "js" / name for name in SCRIPTS}}
JS = "text/javascript; charset=utf-8"


@lru_cache(maxsize=2)
def labels(lang):
    name = "zh.json" if lang == "zh" else "en.json"
    return json.loads((WEB / "locales" / name).read_text(encoding="utf-8"))


def asset(path, lang="en"):
    lang = "zh" if lang == "zh" else "en"
    if path == "/labels.js":
        data = json.dumps(labels(lang), ensure_ascii=False)
        return f"const ui = Object.freeze({data});".encode(), JS
    if path == "/":
        names = (f"labels.js?lang={lang}", *SCRIPTS)
        scripts = "".join(f'<script defer src="/{name}"></script>' for name in names)
        strings = dict(labels(lang), language="zh-CN" if lang == "zh" else "en")
        template = (WEB / "index.html").read_text(encoding="utf-8")
        page = re.sub(
            r"{{(\w+)}}",
            lambda m: html.escape(strings[m[1]]),
            template.replace("{{scripts}}", scripts),
        )
        return page.encode(), "text/html; charset=utf-8"
    if path in STATIC:
        mime = JS if path.endswith(".js") else "text/css; charset=utf-8"
        return STATIC[path].read_bytes(), mime
    return None
