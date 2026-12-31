#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Core engine for Paradox Localization Translator v0.7.8.

Features:
- Batch translation via Ollama, LM Studio, OpenAI, Anthropic, Gemini, or OpenAI-compatible APIs
- Resume cache and persistent session checkpoints
- Pause / save-and-stop controller
- Repair untranslated English in Japanese files
- Paradox token protection and QA
- Glossary-aware prompts
- English + Simplified Chinese dual-source translation
- Multi-project queue support through GUI callbacks
"""
from __future__ import annotations

import concurrent.futures
import difflib
from datetime import datetime
import hashlib
import http.client
from functools import lru_cache
import json
import math
import os
import stat
import io
import uuid
import re
import shutil
import sys
import threading
import time
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from contextlib import contextmanager
from contextvars import ContextVar
from collections import Counter
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

import ui_status

import i18n  # 画面・ログの文（第3段）。LLM への指示文とキャッシュのキーには使わない

TRANSLATION_RELATION_ALGORITHM_VERSION = 5
LARGE_RELATION_MIN_EFFECTIVE_KEYS = 200
# 紐付けの判定に使う「情報量で重み付けした一致率」の境目。
# 実データ（HOI4 の Mod 84件・928組）では、元Modごとの最大の一致率が 15% 以下と 40% 以上の
# 2つの山に分かれ、その間が空いていた。境目はこの谷に置く。
RELATION_AUTO_SOURCE_RATE = 0.50          # 元Mod側の重み付き一致率がこれ以上なら自動で紐付け
RELATION_AUTO_PARTIAL_SOURCE_RATE = 0.30  # または元Mod側がこれ以上で、
RELATION_AUTO_PARTIAL_CANDIDATE_RATE = 0.50  # 日本語化Mod側がこれ以上なら自動で紐付け
RELATION_CANDIDATE_SOURCE_RATE = 0.15     # 元Mod側がこれ以上なら候補として示す
# 大きな Mod の一部だけを訳した日本語化：日本語化Mod側の重み付き一致率がこれ以上で、
# 共通キーが LARGE_RELATION_MIN_EFFECTIVE_KEYS 件以上なら、元Mod側が低くても自動で紐付ける。
RELATION_PARTIAL_TRANSLATION_CANDIDATE_RATE = 0.80
# 一部だけの日本語化と見なすには、共通キーが「その元Modに固有のキー」でもあること。
# 共通キーの重みの平均が、最も重いキー（1つの Mod にしか無いキー）の重みのこれ以上であること。
# 割合は全部が国名などの共通キーでも 100% になるため、割合だけでは区別できない。
RELATION_PARTIAL_MIN_SPECIFICITY = 0.50

DEFAULT_MODEL = "qwen3.6:latest"
DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEFAULT_LMSTUDIO_URL = "http://localhost:1234/v1"
DEFAULT_OPENAI_URL = "https://api.openai.com/v1"
DEFAULT_ANTHROPIC_URL = "https://api.anthropic.com/v1"
DEFAULT_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_OPENAI_COMPAT_URL = ""
DEFAULT_TARGET_LANG = "japanese"
CHINESE_BASIS_TARGETS = ("japanese", "korean")
CACHE_FILE_NAME = "translate_cache.json"
SESSION_FILE_NAME = ".plt_session.json"

SOURCE_MANIFEST_NAME = "source_manifest.json"
JOB_META_NAME = "job_meta.json"

_JSON_SAVE_LOCK = threading.RLock()

BATCH_LINE_SEP = "|||"
DUAL_SEP = " ⟪ZH_REF⟫ "

KNOWN_SOURCE_LANGS = [
    "english", "simp_chinese", "german", "french", "spanish",
    "russian", "polish", "braz_por", "japanese", "korean", "turkish",
]

# 翻訳先に選べる言語（Paradox の公式11言語）。言語の情報はここだけに置く。
# script: 文字の種類。品質チェックの分け方に使う
#   japanese＝かな・漢字、han＝漢字（簡体字）、hangul＝ハングル、cyrillic＝キリル文字、latin＝ラテン文字
TARGET_LANGUAGES = {
    "english": {"label": "英語", "name": "English", "script": "latin", "remove_cjk_spaces": False},
    "french": {"label": "フランス語", "name": "French", "script": "latin", "remove_cjk_spaces": False},
    "german": {"label": "ドイツ語", "name": "German", "script": "latin", "remove_cjk_spaces": False},
    "spanish": {"label": "スペイン語", "name": "Spanish", "script": "latin", "remove_cjk_spaces": False},
    "japanese": {"label": "日本語", "name": "Japanese", "script": "japanese", "remove_cjk_spaces": True, "cjk_space_rule": "japanese"},
    "korean": {"label": "韓国語", "name": "Korean", "script": "hangul", "remove_cjk_spaces": False},
    "polish": {"label": "ポーランド語", "name": "Polish", "script": "latin", "remove_cjk_spaces": False},
    "braz_por": {"label": "ポルトガル語（ブラジル）", "name": "Brazilian Portuguese", "script": "latin", "remove_cjk_spaces": False},
    "russian": {"label": "ロシア語", "name": "Russian", "script": "cyrillic", "remove_cjk_spaces": False},
    "simp_chinese": {"label": "簡体字中国語", "name": "Simplified Chinese", "script": "han", "remove_cjk_spaces": True, "cjk_space_rule": "zh_punctuation"},
    "turkish": {"label": "トルコ語", "name": "Turkish", "script": "latin", "remove_cjk_spaces": False},
}

# ゲームが読める言語（2026-10-11、この Mac のゲーム本体の localization フォルダで確認。
# EU5 は未導入のため Steam の対応言語）。CK3 は clausewitz/jomini に braz_por・turkish があるが、
# ゲーム本文（game/localization）には無いので 9 言語とする。
GAME_LANGUAGES = {
    "Crusader Kings III": ("english", "french", "german", "spanish", "japanese", "korean",
                           "polish", "russian", "simp_chinese"),
    "Hearts of Iron IV": ("english", "french", "german", "spanish", "japanese", "korean",
                          "polish", "braz_por", "russian", "simp_chinese"),
    "Stellaris": ("english", "french", "german", "spanish", "japanese", "korean",
                  "polish", "braz_por", "russian", "simp_chinese"),
    "Victoria 3": tuple(TARGET_LANGUAGES),
    "Europa Universalis V": tuple(TARGET_LANGUAGES),
    "Europa Universalis IV": ("english", "french", "german", "spanish"),
    "Imperator: Rome": ("english", "french", "german", "spanish", "russian", "simp_chinese"),
}
# 対応言語を調べるときだけ使う。Mod の自動探索の対象（PARADOX_STEAM_GAMES）は増やさない。
_GAME_LANGUAGE_PATH_HINTS = {
    "Crusader Kings III": ("1158310", "Crusader Kings III"),
    "Hearts of Iron IV": ("394360", "Hearts of Iron IV"),
    "Stellaris": ("281990", "Stellaris"),
    "Victoria 3": ("529340", "Victoria 3"),
    "Europa Universalis V": ("3450310", "Europa Universalis V"),
    "Europa Universalis IV": ("236850", "Europa Universalis IV"),
    "Imperator: Rome": ("859580", "Imperator"),
}
_PRESET_GAMES = {"CK3": "Crusader Kings III", "HOI4": "Hearts of Iron IV", "Stellaris": "Stellaris",
                 "Victoria 3": "Victoria 3", "EU5": "Europa Universalis V"}


def target_language_label(lang: str) -> str:
    return TARGET_LANGUAGES.get(lang, {}).get("label", lang)


def target_language_name(lang: str) -> str:
    """指示文（英語のテンプレート）に書く言語名。"""
    return TARGET_LANGUAGES.get(lang, {}).get("name", lang)


def target_language_script(lang: str) -> str:
    return TARGET_LANGUAGES.get(lang, {}).get("script", "latin")


def game_for_translation(path=None, preset: str = "") -> str:
    """Mod の場所（Workshop の appid か Documents の Mod フォルダ）から、分からなければプリセットからゲームを推定する。"""
    raw = str(path or "").replace("\\", "/").lower()
    for game, (appid, docs_name) in _GAME_LANGUAGE_PATH_HINTS.items():
        if f"/workshop/content/{appid}/" in raw or f"/{docs_name.lower()}/mod/" in raw:
            return game
    return _PRESET_GAMES.get(preset, "")


def game_language_warning(target_lang: str, path=None, preset: str = "") -> str:
    """ゲームが読めない言語へ翻訳しようとしているなら説明を返す。問題なし・ゲーム不明なら空文字。"""
    game = game_for_translation(path, preset)
    supported = GAME_LANGUAGES.get(game)
    if not supported or target_lang in supported:
        return ""
    names = "・".join(i18n.t("lang." + x) for x in supported)
    basis = bool(game_for_translation(path, ""))
    return (i18n.t('u9.unsupported_game_language' if basis else 'u9.unsupported_game_language_with_preset', game=game, target_name=i18n.t("lang." + target_lang), target_lang=target_lang, supported_game=game, supported_languages=names))

LINE_PREFIX = re.compile(
    r'^(?P<indent>\s*)(?P<key>[A-Za-z0-9_.\-\'&][A-Za-z0-9_.\-\'& ]*)\s*:\s*'
    r'(?P<version>\d+\s+)?"'
)
HEADER_PATTERN = re.compile(r'^\s*l_(?P<lang>[a-z_]+)\s*:\s*$')

PROTECT_PATTERNS = [
    # £ のアイコンは「£名前£」のほか、閉じの £ を書かない「£名前」（後ろの空白や記号で終わる）と、「£名前|コマ番号」がある（HOI4）。
    # 以前の £[^£]+£ は閉じの無いアイコンを守れず、「£A  £B」では次のアイコンの £ までを1つと取り違えた（v0.12.0 で修正）。
    r'\[[^\[\]]*\]', r'\$[^\$]+\$', r'£[A-Za-z0-9_\-]+(?:\|[A-Za-z0-9_]+)?£?', r'@[A-Za-z_]+!',
    r'§[A-Za-z!]', r'#[A-Za-z_]+(?:;[^#]*)?', r'#!', r'\\n', r'\\"',
]
PROTECT_RE = re.compile('(' + '|'.join(PROTECT_PATTERNS) + ')')


# HOI4 のアイコンは「£名前£」のほか、閉じの £ を書かずに後ろの半角スペースで名前を終える書き方（「£trigger_no 文」）がある。
# その空白を取るとアイコン名が後ろの文字とつながって表示が壊れるので、閉じの無いアイコンは書式の記号として扱い、前後の空白を残す。
_SPACING_TOKEN_RE = None


def _is_katakana_word_char(character: str) -> bool:
    """名前の一部になるカタカナ（長音「ー」を含む。中黒「・」と記号は含めない）。"""
    return len(character) == 1 and ("\u30a1" <= character <= "\u30fa" or character in "ーヽヾ")


def normalize_cjk_spacing(text: str, target_lang: str) -> tuple[str, int]:
    """Apply language-specific ASCII spacing rules without altering protected tokens."""
    if not TARGET_LANGUAGES.get(target_lang, {}).get("remove_cjk_spaces", False):
        return text, 0
    spacing_rule = TARGET_LANGUAGES[target_lang].get("cjk_space_rule", "japanese")

    def character_kind(character):
        codepoint = ord(character)
        if spacing_rule == "zh_punctuation":
            if character in "，。、；：？！）》」』〉】":
                return "zh_close"
            if character in "（《「『〈【":
                return "zh_open"
            if any(start <= codepoint <= end for start, end in (
                (0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF),
                (0x20000, 0x323AF),
            )):
                return "zh_text"
            return "other"
        if any(start <= codepoint <= end for start, end in (
            (0x3001, 0x303F), (0x3040, 0x30FF), (0x31F0, 0x31FF),
            (0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF),
            (0xFE10, 0xFE19), (0xFE30, 0xFE6F), (0xFF01, 0xFF60),
            (0xFFE0, 0xFFE6), (0x20000, 0x323AF),
        )):
            return "cjk"
        if character.isascii() and character.isalnum():
            return "alnum"
        return "other"

    atoms = []
    cursor = 0
    for match in _SPACING_TOKEN_RE.finditer(text):
        atoms.extend(("space" if piece.startswith(" ") else character_kind(piece), piece)
                     for piece in re.findall(r" +|.", text[cursor:match.start()], re.DOTALL))
        token = match.group()
        kind = ("protected" if token.startswith("£") and not token.endswith("£") else
                "variable" if token.startswith(("[", "$", "£")) else
                "color_end" if token == "§!" else
                "color_start" if token.startswith("§") else "protected")
        atoms.append((kind, token))
        cursor = match.end()
    atoms.extend(("space" if piece.startswith(" ") else character_kind(piece), piece)
                 for piece in re.findall(r" +|.", text[cursor:], re.DOTALL))
    output = []
    removed = 0
    for index, (kind, piece) in enumerate(atoms):
        if spacing_rule == "zh_punctuation":
            if kind == "space" and piece == " " and 0 < index < len(atoms) - 1:
                previous, following = atoms[index - 1], atoms[index + 1]
                if ((previous[0] == "zh_text" and following[0] == "zh_close")
                        or (previous[0] == "zh_open" and following[0] == "zh_text")):
                    removed += len(piece)
                    continue
            output.append(piece)
            continue
        if kind == "space" and 0 < index < len(atoms) - 1:
            left, right = atoms[index - 1][0], atoms[index + 1][0]
            if ((left == "cjk" and right in {"cjk", "alnum", "variable", "color_end"})
                    or (right == "cjk" and left in {"cjk", "alnum", "variable", "color_start"})):
                removed += len(piece)
                # カタカナの語どうしの空白（外国の名前の区切り。例「ブリストル ブレニム」）は、取らずに中黒「・」にする（著者の判断）。
                if (left == right == "cjk" and _is_katakana_word_char(atoms[index - 1][1])
                        and _is_katakana_word_char(atoms[index + 1][1])):
                    output.append("・")
                continue
        output.append(piece)
    return "".join(output), removed


PLACEHOLDER_PREFIX = "@@"
PLACEHOLDER_SUFFIX = "@@"
PLACEHOLDER_RE = re.compile(re.escape(PLACEHOLDER_PREFIX) + r'(\d+)' + re.escape(PLACEHOLDER_SUFFIX))
# 閉じ記号が崩れたプレースホルダ（@@0@・@@0）。消してよいのは閉じ記号の残りの @ だけで、後ろの訳文は残す。
PLACEHOLDER_FALLBACK_RE = re.compile(re.escape(PLACEHOLDER_PREFIX) + r'(\d+)@?')
_SPACING_TOKEN_RE = PROTECT_RE  # 閉じの無い £ のアイコンも PROTECT_RE が1つの記号として見分ける

GAME_PRESETS = {
    "General": "Paradox Interactiveゲーム全般。簡潔で自然なUI日本語を優先する。",
    "CK3": "Crusader Kings III。中世の称号・封建制・宮廷・宗教・制度の歴史語彙を重視する。",
    "Victoria 3": "Victoria 3。19世紀の政治・経済・産業・外交用語を重視する。",
    "HOI4": "Hearts of Iron IV。20世紀前半の軍事・政治・外交・装備用語を重視する。",
    "Stellaris": "Stellaris。SF、宇宙政治、技術、艦船、異星文明の用語を自然に訳す。",
    "EU5": "Europa Universalis V。中世後期から近世・近代初期の政治・外交・宗教・交易・軍事・制度語彙を重視する。",
}

# 日本語以外の翻訳先で使う英語版のプリセット（日本語版 GAME_PRESETS と同じキー）。
GAME_PRESETS_EN = {
    "General": "Paradox Interactive games in general. Prefer short, natural UI wording.",
    "CK3": "Crusader Kings III. Use medieval vocabulary for titles, feudalism, courts, religion and institutions.",
    "Victoria 3": "Victoria 3. Use 19th-century political, economic, industrial and diplomatic terms.",
    "HOI4": "Hearts of Iron IV. Use early 20th-century military, political, diplomatic and equipment terms.",
    "Stellaris": "Stellaris. Translate science-fiction, space politics, technology, ship and alien-civilization terms naturally.",
    "EU5": ("Europa Universalis V. Use late-medieval to early-modern vocabulary for politics, diplomacy, "
            "religion, trade, warfare and institutions."),
}

# 言語ごとの書き方の注意（英語版の指示文に足す）。
_TARGET_STYLE_NOTES = {
    "simp_chinese": "Write in Simplified Chinese characters, not Traditional Chinese.",
    "braz_por": "Use Brazilian Portuguese spelling and vocabulary, not European Portuguese.",
    "spanish": "Use neutral Spanish that reads naturally in a game interface.",
    "korean": "Write in Hangul; do not leave English words untranslated unless they are proper names.",
    "russian": "Write in Cyrillic; do not leave English words untranslated unless they are proper names.",
}


class StopRequested(Exception):
    pass


@dataclass
class TranslationController:
    pause_event: threading.Event = field(default_factory=threading.Event)
    stop_event: threading.Event = field(default_factory=threading.Event)
    save_stop_event: threading.Event = field(default_factory=threading.Event)
    progress_callback: Optional[Callable[[dict], None]] = None
    checkpoint_callback: Optional[Callable[[dict], None]] = None
    runtime_settings: dict = field(default_factory=dict)
    confirmed_dictionaries: dict = field(default_factory=dict, repr=False)
    approved_sources: dict = field(default_factory=dict, repr=False)
    settings_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def pause(self):
        self.pause_event.set()

    def resume(self):
        self.pause_event.clear()

    def request_stop(self, save: bool = True):
        if save:
            self.save_stop_event.set()
        self.stop_event.set()

    def wait_if_paused(self):
        while self.pause_event.is_set() and not self.stop_event.is_set():
            time.sleep(0.15)
        if self.stop_event.is_set():
            raise StopRequested()

    def notify(self, **payload):
        if self.progress_callback:
            self.progress_callback(payload)

    def checkpoint(self, payload: dict):
        if self.checkpoint_callback:
            self.checkpoint_callback(payload)

    def update_runtime_settings(self, **settings):
        """Update settings used from the next safe batch boundary."""
        with self.settings_lock:
            self.runtime_settings.update({k: v for k, v in settings.items() if v is not None})

    def get_runtime_settings(self) -> dict:
        with self.settings_lock:
            # Confirmed jobs use the exact options and term metadata from the estimate.
            if self.confirmed_dictionaries:
                return {}
            return dict(self.runtime_settings)


def decode_text_bytes(data: bytes) -> tuple[str, str]:
    """Decode text bytes with BOM-aware UTF detection.

    Returns ``(text, encoding_name)``.  UTF-32 BOMs are checked before
    UTF-16 because UTF-32 LE begins with the same ``FF FE`` prefix.
    """
    # Some Workshop files contain a UTF-8 BOM prepended to an already BOM-marked
    # UTF-16/UTF-32 file.  Treat these mixed BOMs as a recoverable producer error
    # instead of trying to decode the inner UTF-16 bytes as UTF-8.
    if data.startswith(b"\xef\xbb\xbf\xff\xfe\x00\x00"):
        return data[3:].decode("utf-32-le").lstrip("\ufeff"), "utf-8-bom+utf-32-le"
    if data.startswith(b"\xef\xbb\xbf\x00\x00\xfe\xff"):
        return data[3:].decode("utf-32-be").lstrip("\ufeff"), "utf-8-bom+utf-32-be"
    if data.startswith(b"\xef\xbb\xbf\xff\xfe"):
        return data[3:].decode("utf-16-le").lstrip("\ufeff"), "utf-8-bom+utf-16-le"
    if data.startswith(b"\xef\xbb\xbf\xfe\xff"):
        return data[3:].decode("utf-16-be").lstrip("\ufeff"), "utf-8-bom+utf-16-be"
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig"), "utf-8-sig"
    if data.startswith(b"\xff\xfe\x00\x00"):
        return data.decode("utf-32-le").lstrip("\ufeff"), "utf-32-le"
    if data.startswith(b"\x00\x00\xfe\xff"):
        return data.decode("utf-32-be").lstrip("\ufeff"), "utf-32-be"
    if data.startswith(b"\xff\xfe"):
        return data.decode("utf-16-le").lstrip("\ufeff"), "utf-16-le"
    if data.startswith(b"\xfe\xff"):
        return data.decode("utf-16-be").lstrip("\ufeff"), "utf-16-be"
    # BOM-less UTF-16 can also be valid UTF-8 bytes because NUL is legal in
    # UTF-8. Detect the common alternating-NUL pattern before accepting UTF-8.
    if len(data) >= 4:
        even_nuls = data[0::2].count(0)
        odd_nuls = data[1::2].count(0)
        half = max(1, len(data) // 2)
        if odd_nuls >= half * 0.30 and even_nuls <= half * 0.05:
            try:
                return data.decode("utf-16-le").lstrip("\ufeff"), "utf-16-le"
            except UnicodeDecodeError:
                pass
        if even_nuls >= half * 0.30 and odd_nuls <= half * 0.05:
            try:
                return data.decode("utf-16-be").lstrip("\ufeff"), "utf-16-be"
            except UnicodeDecodeError:
                pass
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError as utf8_error:
        # Final conservative fallback for uncommon BOM-less UTF-16 text.
        for enc in ("utf-16-le", "utf-16-be"):
            try:
                text = data.decode(enc)
            except UnicodeDecodeError:
                continue
            if text.count("\x00") <= max(1, len(text) // 20):
                return text.lstrip("\ufeff"), enc
        raise utf8_error


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        text, _encoding = decode_text_bytes(path.read_bytes())
        return json.loads(text)
    except Exception:
        return default


_TRANSLATION_LOCK = threading.RLock()
_written_paths = ContextVar("written_paths", default=None)


def written_paths():
    return tuple(_written_paths.get() or ())


@contextmanager
def translation_write(*, wait=True, track=False):
    """One reentrant gate covers individual files and whole directory swaps."""
    if not _TRANSLATION_LOCK.acquire(blocking=wait):
        raise OSError(i18n.t("u7.history.busy"))
    token = _written_paths.set({}) if track else None
    try:
        yield
    finally:
        if token is not None:
            _written_paths.reset(token)
        _TRANSLATION_LOCK.release()


def _backup_digest(saved, expected):
    if isinstance(saved, Path) and load_json(saved / "manifest.json", {}).get("digest") != expected:
        raise OSError(f"{saved} — " + i18n.t("u7.guard.changed"))
    return expected


def _check_before_replace(path, expected):
    if _fingerprint(path) != expected:
        raise OSError(f"{path} — " + i18n.t("u7.guard.changed"))


def translation_backup_root():
    """The GUI supplies its active data root. Standalone runs use the same default."""
    base = os.environ.get("PARADOX_TRANSLATOR_DATA_ROOT")
    return (Path(base) if base else Path.home() / "Documents" / "Paradox Localization Translator") / "バックアップ"


def _history_root():
    return Path(translation_backup_root()).resolve() / "files"


def _mod_label(path):
    for parent in path.parents:
        if is_localization_dir_name(parent.name):
            return detect_mod_name(parent.parent)
    return path.parent.parent.name if path.parent.name in KNOWN_SOURCE_LANGS else path.parent.name


def _line_changes(before, after):
    def lines(raw):
        try:
            value, encoding = decode_text_bytes(raw)
        except UnicodeError:
            value, encoding = raw.decode("utf-8", "backslashreplace"), "?"
        return localization_lines(value, keepends=True), encoding
    old, enc1 = lines(before)
    new, enc2 = lines(after or b"")
    count = 0
    changes = [enc1 + " → " + (enc2 if after is not None else "∅")]
    for tag, a, b, x, y in difflib.SequenceMatcher(None, old, new).get_opcodes():
        if tag == "equal":
            continue
        count += max(b - a, y - x)
        for sign, rows, start, end in (("-", old, a, b), ("+", new, x, y)):
            for n in range(start, end):
                line = rows[n].rstrip("\r\n")
                ending = rows[n][len(line):].encode("unicode_escape").decode("ascii")
                changes.append(f"{sign} {n+1}  {line}  [{ending}]")
    return count, "\n".join(changes)


def _save_before_change(path, before, after, mod=None):
    """Use the QA backup layout, one immutable entry per change, including deletions."""
    root = _history_root()
    if root.is_symlink() or path.is_relative_to(root.parent):
        raise ValueError(str(path))
    count, changes = _line_changes(before, after)
    folder = create_qa_repair_backup_dir(root, uuid.uuid4().hex)
    saved = _backup_qa_repair_target(path, folder, path.parent)
    if saved.read_bytes() != before:
        raise OSError(str(saved))
    diff = folder / "changes.pending"
    diff.write_text(changes, encoding="utf-8")
    data = {
        "schema": 2, "kind": "translation_file", "created_at": datetime.now().astimezone().isoformat(timespec="microseconds"),
        "files": [{"original": str(path), "backup": str(saved.relative_to(folder))}],
        "mod": mod or _mod_label(path), "count": count,
        "digest": hashlib.sha256(before).hexdigest(),
        "after": None if after is None else hashlib.sha256(after).hexdigest(),
    }
    manifest = folder / "manifest.json"
    save_json(manifest, data)
    for file in (saved, diff, manifest):
        # Windows requires write access to flush. Only adjust our private copy.
        mode = file.stat().st_mode
        readonly = os.name == "nt" and file == saved and not mode & stat.S_IWRITE
        if readonly:
            file.chmod(mode | stat.S_IWRITE)
        try:
            with file.open("r+b" if os.name == "nt" else "rb") as stream:
                os.fsync(stream.fileno())
        finally:
            if readonly:
                file.chmod(mode)
    if load_json(manifest, None) != data or path.read_bytes() != before:
        raise OSError(str(path))
    return folder


def _backup_inventory(folder):
    """Only inspect the two levels owned by a file backup. Never follow a link."""
    root = _history_root()
    if (root.is_symlink() or folder.parent != root or folder.resolve() != folder
            or not folder.is_dir() or not re.fullmatch(r"\d{8}_\d{6}_[0-9a-f]{32}", folder.name)):
        raise ValueError(str(folder))
    paths = list(folder.iterdir())
    files = folder / "files"
    if not files.is_symlink() and files.is_dir():
        paths.extend(files.iterdir())
    return sorted(paths)


def _read_backup(folder):
    manifest = folder / "manifest.json"
    if manifest.is_symlink() or (folder / "files").is_symlink() or not manifest.is_file():
        raise ValueError(str(manifest))
    data = load_json(manifest, {})
    if data["kind"] != "translation_file" or data["schema"] != 2:
        raise ValueError(str(folder))
    record, = data["files"]
    path = Path(record["original"])
    saved = folder / "files" / path.name
    pending = (folder / "changes.pending").exists()
    diff = folder / ("changes.pending" if pending else "changes.txt")
    if (not path.is_absolute() or path.resolve() != path or path.suffix.lower() not in (".yml", ".yaml")
            or path.is_relative_to(folder.parent.parent) or saved.resolve() != saved or diff.is_symlink() or not saved.is_file() or not diff.is_file()
            or record["backup"] != str(saved.relative_to(folder))):
        raise ValueError(str(folder))
    return dict(entry_root=folder, target_root=path, backup=saved, mod=data["mod"], pending=pending, diff=diff,
                count=int(data["count"]), created_at=data["created_at"], digest=data["digest"])


def _backup_entry(folder):
    paths = _backup_inventory(folder)
    try:
        entry = _read_backup(folder)
        entry["incomplete"] = False
    except (KeyError, TypeError, ValueError, OSError):
        # Copy, manifest or diff creation may have stopped at any point. Do not
        # infer a restore destination from a partial or unreadable manifest.
        entry = dict(entry_root=folder, target_root=folder, mod=folder.name,
                     pending=False, incomplete=True, created_at=folder.name[:15], count=None)
    stat = folder.stat()
    entry["identity"] = (stat.st_dev, stat.st_ino)
    original = folder / "original"
    if original in paths:
        retained = original.lstat()
        entry["retained"] = (retained.st_ino, retained.st_size, retained.st_mtime_ns)
    entry["size"] = sum(p.lstat().st_size for p in paths if p.is_symlink() or not p.is_dir())
    return entry


def file_backups():
    root = _history_root()
    if root.is_dir() and not root.is_symlink():
        for folder in root.iterdir():
            try:
                yield _backup_entry(folder)
            except (OSError, ValueError):
                continue


def _verified_backup(row, *, deleting=False):
    current = _backup_entry(row["entry_root"])
    # Finder may have added metadata since the list was displayed.
    if ((current["incomplete"] and not deleting)
            or any(current[k] != row.get(k) for k in current if k != "size")):
        raise ValueError(str(row["entry_root"]))
    return current


def file_changes(row):
    current = _verified_backup(row)
    text = current["diff"].read_text(encoding="utf-8")
    original = current["entry_root"] / "original"
    if not original.is_symlink() and original.is_file():
        text += f"\n{current['backup']}\n{original}"
        if _fingerprint(original) != current["digest"]:
            text += "\n" + _line_changes(current["backup"].read_bytes(), original.read_bytes())[1]
    return text


def restore_file_backup(row):
    with _TRANSLATION_LOCK:
        current = _verified_backup(row)
        raw = current["backup"].read_bytes()
        if hashlib.sha256(raw).hexdigest() != current["digest"]:
            raise ValueError(str(current["backup"]))
        path = current["target_root"]
        path.parent.mkdir(parents=True, exist_ok=True)
        _replace_translation(path, payload=raw, mod=current["mod"])


class BackupDeletionError(OSError):
    def __init__(self, cause, folder, left):
        self.folder = folder
        self.items = "\n".join(left)
        self.cause = cause
        super().__init__(f"{cause}\n{folder}\n{self.items}")


def delete_file_backup(row):
    """Delete the selected file record only. Never apply generations or age limits."""
    with _TRANSLATION_LOCK:
        current = _verified_backup(row, deleting=True)
        folder = current["entry_root"]
        if _pending_file(folder).exists():
            raise ValueError(str(_pending_file(folder)))
        files = folder / "files"
        try:
            paths = _backup_inventory(folder)
            # Preflight the whole selection before removing even one file.
            copies = []
            for path in paths:
                if path.is_symlink():
                    raise ValueError(str(path))
                if path == files and path.is_dir():
                    continue
                if not path.is_file():
                    raise ValueError(str(path))
                if path.name.startswith("."):
                    continue
                if path.parent == files and path.suffix.lower() in (".yml", ".yaml"):
                    copies.append(path)
                elif path.parent != folder or not (
                        path.name in {"changes.pending", "changes.txt", "manifest.json", "original"}
                        or re.fullmatch(r"manifest\.json\.[a-zA-Z0-9_-]+\.tmp", path.name)):
                    raise ValueError(str(path))
            if len(copies) > 1 or (copies and not current["incomplete"] and copies != [current["backup"]]):
                raise ValueError(str(files))
            for path in sorted(paths, key=lambda p: (not p.name.startswith("."), p.name == "manifest.json")):
                if path != files:
                    path.unlink()
            if files.exists():
                files.rmdir()
            folder.rmdir()
        except (OSError, ValueError) as exc:
            try:
                left = [str(p.relative_to(folder)) for p in _backup_inventory(folder)]
            except (OSError, ValueError) as scan_error:
                left = [str(scan_error)]
            raise BackupDeletionError(exc, folder, left) from exc


def _prepare_translation(path, after, mod=None):
    if not path.exists():
        return after is not None
    before = path.read_bytes()
    if before == after:
        return False
    return _save_before_change(path, before, after, mod)


def _mark_written(folder):
    if isinstance(folder, Path):
        try:
            (folder / "changes.pending").rename(folder / "changes.txt")
        except OSError:
            # The translation was written. Keep the backup and show an unconfirmed status.
            pass


def _pending_file(folder):
    return _history_root().parent / "restore-pending" / ("file-" + folder.name + ".json")


def _publish_file(path, temp, saved, expected):
    """Keep the verified copy on every medium. A second name can catch late writes."""
    if isinstance(saved, Path):
        try:
            os.link(path, saved / "original")
        except OSError:
            # Different volumes and some filesystems do not support hard links.
            pass
    _check_before_replace(path, _backup_digest(saved, expected))
    if temp is None:
        path.unlink()
    else:
        temp.replace(path)
        if (written := _written_paths.get()) is not None:
            written[path] = True
    _mark_written(saved)


def recover_interrupted_file(marker, confirm):
    with translation_write():
        folder = _history_root() / marker.stem.removeprefix("file-")
        if marker != _pending_file(folder) or load_json(marker, {}) != {"file": str(folder)}:
            raise ValueError(str(marker))
        _backup_inventory(folder)
        row = _read_backup(folder)
        path = row["target_root"]
        original = folder / "original"
        if os.path.lexists(path):
            # A completed placement or a concurrent editor owns this name.
            marker.unlink()
            return
        if original.is_symlink() or not original.is_file():
            raise OSError(str(original))
        if confirm(path, original) and not os.path.lexists(path):
            _replace_translation(path, backup=original)
            marker.unlink()


def _delete_translation(path):
    with _TRANSLATION_LOCK:
        if path.is_symlink():
            raise ValueError(str(path))
        expected = _fingerprint(path)
        if saved := _prepare_translation(path.resolve(), None):
            _publish_file(path, None, saved, expected)


def _replace_translation(path: Path, *, text=None, backup=None, payload=None, mod=None):
    """Stage, verify an independent backup of any different old bytes, then replace."""
    path = Path(path).resolve()
    if payload is None:
        payload = Path(backup).read_bytes() if backup is not None else text.encode("utf-8")
    with _TRANSLATION_LOCK:
        expected = _fingerprint(path)
        temp = path.with_name(f".plt-{uuid.uuid4().hex}.tmp")
        try:
            with temp.open("xb") as stream:
                stream.write(payload)
            if path.exists() and not os.access(path, os.W_OK):
                raise PermissionError(str(path))
            if backup is not None:
                shutil.copystat(backup, temp)
            elif path.exists():
                shutil.copymode(path, temp)
            if saved := _prepare_translation(path, payload, mod):
                _publish_file(path, temp, saved, expected)
        finally:
            temp.unlink(missing_ok=True)


def save_json(path: Path, data):
    """Atomically save JSON without sharing a fixed .tmp name across threads.

    A process-wide lock serializes JSON writes while a unique temporary file in the
    destination directory prevents competing callbacks/checkpoints from deleting
    each other's temporary file.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    with _JSON_SAVE_LOCK:
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent,
                prefix=path.name + ".", suffix=".tmp", delete=False
            ) as fh:
                fh.write(payload)
                fh.flush()
                tmp_path = Path(fh.name)
            tmp_path.replace(path)
        finally:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass


def load_cache(path: Path) -> dict:
    try:
        text, _ = decode_text_bytes(Path(path).read_bytes())
        cache = json.loads(text)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(i18n.t("u9.cache_unreadable")) from exc
    if not isinstance(cache, dict):
        raise ValueError(i18n.t("u9.cache_unreadable"))
    return cache


def save_cache(path: Path, cache: dict):
    save_json(path, cache)


def glossary_file_problem(path: Path) -> str:
    try:
        text, _encoding = decode_text_bytes(Path(path).read_bytes())
        data = json.loads(text)
    except FileNotFoundError:
        return ""
    except json.JSONDecodeError as exc:
        return i18n.t('u9.glossary_json_line', line=exc.lineno, error=exc.msg)
    except (OSError, UnicodeError) as exc:
        return i18n.t('u9.glossary_json_error', error=exc)
    if isinstance(data, dict):
        return ""
    format_name = i18n.t('u9.glossary_list_format') if isinstance(data, list) else i18n.t('u9.glossary_non_dict_format')
    problem = (
        i18n.t('u9.glossary_unsupported_format', format_name=format_name)
    )
    if isinstance(data, list) and data and isinstance(data[0], dict):
        if "term" in data[0] and "translation" in data[0]:
            problem = i18n.t('u9.glossary_paratranz_format', format_name=format_name)
    return problem


def glossary_path_for_language(base_path, target_lang) -> Path:
    """翻訳先の言語の用語集のパス。日本語は今の glossary.json、ほかは同じフォルダの <名前>_<言語>.json。"""
    base_path = Path(base_path)
    if target_lang == DEFAULT_TARGET_LANG or base_path.stem.casefold().endswith("_" + target_lang):
        return base_path
    return base_path.with_name(f"{base_path.stem}_{target_lang}.json")


class GlossaryLanguageError(ValueError):
    """The selected file explicitly names a different or unsupported language."""


# Reserve language suffixes, not arbitrary words in a custom glossary name.
_UNSUPPORTED_GLOSSARY_SUFFIXES = (
    "_trad_chinese", "_traditional_chinese", "_zh_tw", "_zh-tw", "_zh_hant", "_zh-hant",
    "_zh_hk", "_zh-hk", "_portuguese", "_pt_pt", "_pt-pt",
)


def translation_glossary_path(base, target, *, resolved=False, must_exist=True, strict=False):
    """Check explicit language tags even for a concrete path supplied to the core API."""
    if not base:
        return None
    stem = Path(base).stem.casefold()
    language = next((lang for lang in TARGET_LANGUAGES if stem.endswith("_" + lang)), None)
    if target not in TARGET_LANGUAGES or stem.endswith(_UNSUPPORTED_GLOSSARY_SUFFIXES):
        if strict:
            raise GlossaryLanguageError(i18n.t("glossary.unsupported"))
        return None
    if language and language != target:
        if strict:
            raise GlossaryLanguageError(i18n.t("glossary.mismatch", language=i18n.t("lang." + language)))
        return None
    path = Path(base) if resolved else glossary_path_for_language(base, target)
    return path if not must_exist or path.is_file() else None


def _translation_dictionary(base, target, *, resolved=False):
    path = translation_glossary_path(base, target, resolved=resolved)
    if path is None:
        return {}, {}
    return load_glossary(path), load_glossary_term_meta(path)


def _applied_glossary(settings, target, terms, meta):
    # A missing setting means keep the caller's dictionary, including its notes.
    # An empty field or absent file must never revive an earlier selection.
    if settings.get("glossary_path") is None:
        return terms, meta
    return _translation_dictionary(settings["glossary_path"], target)


def _qa_glossary(controller, target, terms, meta):
    settings = controller.get_runtime_settings() if controller else {}
    return _applied_glossary(settings, target, terms, meta)


def load_glossary(path: Optional[Path]) -> dict:
    if not path:
        return {}
    data = load_json(path, {})
    if not isinstance(data, dict):
        return {}
    out = {}
    for k, v in data.items():
        key = str(k)
        if not key.strip():
            continue
        if isinstance(v, str):
            out[key] = v
        elif isinstance(v, list):
            first = next((item for item in v if isinstance(item, str) and item.strip()), None)
            if first is not None:
                out[key] = first
        elif v is None or isinstance(v, dict):
            continue
        else:
            out[key] = str(v)
    return out


def _glossary_first_usable_string(values: list) -> Optional[str]:
    return next((item for item in values if isinstance(item, str) and item.strip()), None)


def _glossary_entry_is_loaded(key, value) -> bool:
    if not str(key).strip():
        return False
    if isinstance(value, str):
        return True
    if isinstance(value, list):
        return _glossary_first_usable_string(value) is not None
    if value is None or isinstance(value, dict):
        return False
    return True


def _merge_glossary_with_raw(raw: dict, glossary: dict) -> dict:
    """Merge updated glossary entries against existing raw JSON values before saving."""
    out = {}
    handled = set()
    for raw_k, raw_v in raw.items():
        if raw_k in glossary:
            handled.add(raw_k)
            new_val = glossary[raw_k]
            if isinstance(raw_v, list) and isinstance(new_val, str):
                first_idx = next(
                    (idx for idx, item in enumerate(raw_v) if isinstance(item, str) and item.strip()),
                    None,
                )
                if first_idx is None:
                    out[raw_k] = new_val
                elif new_val == raw_v[first_idx]:
                    out[raw_k] = raw_v
                else:
                    merged_list = [new_val]
                    seen = {new_val}
                    for item in raw_v[first_idx + 1 :]:
                        if isinstance(item, str) and item.strip() and item not in seen:
                            merged_list.append(item)
                            seen.add(item)
                    out[raw_k] = merged_list
            else:
                out[raw_k] = new_val
        elif not _glossary_entry_is_loaded(raw_k, raw_v):
            out[raw_k] = raw_v
    for k, v in glossary.items():
        if k not in handled:
            out[k] = v
    return out


def save_glossary(path: Path, glossary: dict, *, preserve_raw: bool = True, rename=None, removed=None):
    """With removed supplied, apply only the given edits to the latest file."""
    path = Path(path)
    if not preserve_raw:
        save_json(path, glossary)
        return
    with _JSON_SAVE_LOCK:
        if removed is None:
            existing_raw = load_json(path, {})
        else:
            try:
                text, _encoding = decode_text_bytes(path.read_bytes())
                existing_raw = json.loads(text)
            except FileNotFoundError:
                existing_raw = {}
            except (OSError, ValueError, RecursionError):
                return False
            if not isinstance(existing_raw, dict):
                return False
        if rename and isinstance(existing_raw, dict):
            old, new = rename
            if isinstance(existing_raw.get(old), list):
                existing_raw[new] = existing_raw.pop(old)
        if removed is not None:
            for key in removed:
                existing_raw.pop(key, None)
            glossary = {**existing_raw, **glossary}
        payload = _merge_glossary_with_raw(existing_raw, glossary) if isinstance(existing_raw, dict) else glossary
        save_json(path, payload)


# Scope the read-only view to one worker, including manifest generation and QA.
_source_view = ContextVar("source_view", default=None)


@contextmanager
def approved_source(snapshot):
    token = _source_view.set(snapshot)
    try:
        yield
    finally:
        _source_view.reset(token)


class ApprovedSource:
    def __init__(self, root, exclude=None, sparse=None, watch=None):
        self.watch = watch
        self.root = Path(root)
        self.exclude = exclude
        self.files = ({sparse[1]: sparse[2].encode("utf-8")} if sparse else
                      {p: p.read_bytes() for p in gather_yml_files(self.root, exclude)})
        self.jobs = set()
        self.qa_rows = set()

    def has_new_rows(self):
        # Sparse inputs are generated from the original mod directory.
        if self.watch is not None:
            return self.watch.has_new_rows()
        for path in gather_yml_files(self.root, self.exclude):
            try:
                current = path.read_bytes()
                previous = self.files.get(path, b"")
                if current == previous:
                    continue
                def keys(data):
                    lines = localization_lines(decode_text_bytes(data)[0])
                    return Counter(r.group("key").strip() for line in lines if (r := parse_line(line)))
                if keys(current) - keys(previous):
                    return True
            except (OSError, UnicodeError):
                continue
        return False


def read_localization_text_with_encoding(path: Path) -> tuple[str, str]:
    """Read a Paradox localization file with BOM-aware encoding detection.

    UTF-8/UTF-8 BOM and UTF-16 LE/BE are supported, with a conservative
    BOM-less UTF-16 fallback.  If decoding still fails, include the exact path
    in the exception so diagnostics identify the offending file immediately.
    """
    path = Path(path)
    try:
        view = _source_view.get()
        if view is not None and path in view.files:
            return decode_text_bytes(view.files[path])
        return decode_text_bytes(path.read_bytes())
    except UnicodeDecodeError as exc:
        raise UnicodeDecodeError(
            exc.encoding, exc.object, exc.start, exc.end,
            f"{exc.reason}; file={path}"
        ) from exc


def read_localization_text(path: Path) -> str:
    text, _encoding = read_localization_text_with_encoding(path)
    return text


def text_hash(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def _scan_localization_value(text: str, start: int = 0, *, writing: bool = False):
    """値と末尾を分ける。読み書きとも、直前の連続した逆斜線が奇数なら引用符は本文。"""
    slashes = 0
    parts = []
    quotes = []
    for pos in range(start, len(text)):
        ch = text[pos]
        if ch == "\\":
            slashes += 1
            continue
        if ch == '"' and slashes % 2 == 0:
            if writing:
                parts.extend((text[start:pos], '\\"'))
                start = pos + 1
            else:
                quotes.append(pos)
        slashes = 0
    if writing:
        parts.append(text[start:])
        if slashes % 2:
            parts.append("\\")  # この後に書き足す外側の閉じ引用符を保護する。
        return "".join(parts), ""
    # インチや分割台詞では本文中の引用符は対にならない。数ではなく、
    # 右側に空白・注釈しかない引用符を境界の候補とする。
    previous = start
    last_format_end = text.rfind("#!", start)
    for i, pos in enumerate(quotes):
        # 外側が閉じないまま注釈らしい部分に入った。注釈の引用符では閉じない。
        if re.search(r'(?:^|\s)#\s+', text[previous:pos]) and i + 1 < len(quotes):
            return None
        previous = pos + 1
        after = previous
        while after < len(text) and text[after].isspace():
            after += 1
        if after < len(text):
            if text[after] != "#":
                continue
            # 書式の開始・終了を含む区間は本文。切り出せる境界がなければ保留。
            if text.startswith("#!", after):
                continue
            attached = after == previous
            more_quotes = i + 1 < len(quotes)
            if after + 1 < len(text) and not text[after + 1].isspace():
                if last_format_end > after and (attached or more_quotes):
                    continue
                if more_quotes:
                    # "#1" 等は内側の引用。空白で区切られた注釈との区別が
                    # つかない場合に注釈の引用符を外側の閉じにはしない。
                    end = quotes[i + 1]
                    if not any(ch.isspace() for ch in text[after:end]):
                        if not text[end + 1:].strip():
                            return None
                        continue
                    if attached:
                        return None
        return text[start:pos], text[pos + 1:], bool(i % 2)
    return None


def escape_localization_value(value: str) -> str:
    return _scan_localization_value(value, writing=True)[0]


EXTRA_RULES_LIMIT = 2000
EXTRA_RULES_PREFIX_JA = "利用者の追加指示（厳守事項 1〜2 に反する場合は厳守事項を優先）:"
EXTRA_RULES_PREFIX_OTHER = "Additional user instructions (if they conflict with rules 1-2, rules 1-2 take precedence):"


def combine_extra_rules(global_text: str, item_text: str = "") -> str:
    def normalize(text):
        return (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    return "\n".join(value for value in (normalize(global_text), normalize(item_text)) if value)


def validate_extra_rules(text: str) -> tuple[bool, str]:
    return len(text) <= EXTRA_RULES_LIMIT, combine_extra_rules(text)


def _extra_rules_suffix(extra_rules: str, target_lang: str) -> str:
    rules = combine_extra_rules(extra_rules)
    if not rules:
        return ""
    prefix = EXTRA_RULES_PREFIX_JA if (target_lang or DEFAULT_TARGET_LANG) == DEFAULT_TARGET_LANG else EXTRA_RULES_PREFIX_OTHER
    return prefix + "\n" + rules + "\n"


def translation_cache_key(provider: str, model: str, preset: str, source_lang: str,
                          original: str, glossary: Optional[dict] = None,
                          dual_source: bool = False, zh_ref: str = "",
                          translation_mode: str = "standard",
                          target_lang: str = DEFAULT_TARGET_LANG, *, extra_rules: str = "") -> str:
    """Cache key including settings that materially change translation output.

    翻訳先が日本語のときは v0.11.80 までとまったく同じキーにする（利用者のキャッシュを捨てないため）。
    ほかの言語のときだけ翻訳先を加え、別の言語の訳がキャッシュから返らないようにする。
    """
    glossary_blob = json.dumps(glossary or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    cfg_parts = [
        normalize_provider(provider), model or "", preset or "", source_lang or "",
        "dual=1" if dual_source else "dual=0", f"mode={translation_mode}", text_hash(glossary_blob),
        text_hash(zh_ref or "") if dual_source else "no-zh",
    ]
    if (target_lang or DEFAULT_TARGET_LANG) != DEFAULT_TARGET_LANG:
        cfg_parts.append(f"target={target_lang}")
    rules = combine_extra_rules(extra_rules)
    if rules:
        cfg_parts.append(f"rules={text_hash(rules)}")
    cfg_blob = "\n".join(cfg_parts)
    return f"v6:{text_hash(cfg_blob)}:{text_hash(original)}"


def protect_text(value: str):
    tokens = []
    def repl(m):
        tokens.append(m.group(0))
        return f"{PLACEHOLDER_PREFIX}{len(tokens)-1}{PLACEHOLDER_SUFFIX}"
    return PROTECT_RE.sub(repl, value), tokens


def restore_text(translated: str, tokens: list) -> str:
    def repl(m):
        idx = int(m.group(1))
        return tokens[idx] if 0 <= idx < len(tokens) else m.group(0)
    result = PLACEHOLDER_RE.sub(repl, translated)
    if PLACEHOLDER_PREFIX in result:
        result = PLACEHOLDER_FALLBACK_RE.sub(repl, result)
    return result


def extract_protected_tokens(value: str) -> List[str]:
    return PROTECT_RE.findall(value)


def looks_untranslatable(value: str) -> bool:
    stripped = PROTECT_RE.sub('', value).strip()
    return not bool(re.search(r'[A-Za-z0-9\u3040-\u30ff\u4e00-\u9fff]', stripped))


_SCRIPT_RES = {
    "japanese": re.compile(r'[\u3040-\u30ff\u4e00-\u9fff]'),
    "han": re.compile(r'[\u4e00-\u9fff]'),
    "hangul": re.compile(r'[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]'),
    "cyrillic": re.compile(r'[\u0400-\u04ff]'),
}
# ラテン文字以外の「文字」（ラテン文字の翻訳先に残っていたら未翻訳の印）。
_NON_LATIN_LETTER_RE = re.compile(r'[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af\u0400-\u04ff]')


def _letters_outside_script(text: str, script: str) -> int:
    """翻訳先の文字の種類に含まれない文字（ラテン文字・かな・漢字・ハングル・キリル文字）の数。"""
    count = len(re.findall(r'[A-Za-z]', text))
    for name, pattern in (("japanese", re.compile(r'[\u3040-\u30ff]')), ("han", _SCRIPT_RES["han"]),
                          ("hangul", _SCRIPT_RES["hangul"]), ("cyrillic", _SCRIPT_RES["cyrillic"])):
        if name == script or (script == "japanese" and name == "han"):
            continue
        count += len(pattern.findall(text))
    return count


def _english_residue(plain: str) -> bool:
    """訳文に英語の語句がそのまま残っているように見えるか（v0.11.80 の日本語の判定と同じ基準）。"""
    words = re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", plain)
    letters = ''.join(words)
    if not words or len(letters) < 4:
        return False
    if len(words) == 1 and words[0].isupper() and len(words[0]) <= 6:
        return False
    return len(words) >= 2 or (len(words[0]) >= 4 and any(c.islower() for c in words[0]))
def looks_like_chinese_in_japanese(text: str) -> bool:
    """日本語の訳のはずが、中国語（簡体字・繁体字）の文になっていないか（v0.11.81）。

    簡体字は「cp932 で表せない漢字」（常用漢字の剝・頰・塡は除く）、繁体字は日本語と字形が違う旧字の一覧で数え、
    かなが少ないとき、または中国語の機能語があるときに中国語とみなす。漢字だけの日本語の短いラベルは通す。
    """
    plain = PLACEHOLDER_RE.sub('', PROTECT_RE.sub('', text or '')).strip()
    han = re.findall(r'[\u4e00-\u9fff]', plain)
    kana_count = len(re.findall(r'[\u3040-\u30ff]', plain))
    traditional = "國會們說來對發經濟戰爭歷與將讓關廣實舉黨權區縣學體舊歐擴劃灣絕繼續嚴鬥簽團盡隨據傳樂藝參號鐵錢驗賣證處應麼產這雖雙靜亞獨辭兒歲萬譯圍雜壓價戲劍聲擊氣豐營稅觀讀變釋醫圖黑兩單壞寫屬帶廢彈擔數歡殘滿狀稱總臺觸輕辦遲鄰錄險隱靈顯驅"
    japanese_exceptions = "剝頰塡"
    chinese_count = 0
    for character in han:
        if character in japanese_exceptions:
            continue
        if character in traditional:
            chinese_count += 1
            continue
        try:
            character.encode("cp932")
        except UnicodeEncodeError:
            chinese_count += 1
    # 区切りの記号が無い漢字8字以下の短いラベルは、公式の日本語訳にも中国の地名・人名（鄯善、小磯國昭 など）がある。
    # 中国語にしかない字が多いときだけ中国語とみなす。
    short_label = len(han) <= 8 and not re.search(r'[\u3002\uff0c\uff01\uff1f\uff1b\uff1a\u3001]', plain)
    if short_label:
        if chinese_count >= 3 or (chinese_count >= 2 and kana_count == 0 and chinese_count * 2 >= len(han)):
            return True
    elif chinese_count >= 2 or (chinese_count >= 1 and kana_count < len(han) * 0.15):
        return True
    # 日本語は読点に「、」を使う。かなが無く漢字の文に全角のカンマ「，」があれば中国語の文とみなす。
    if kana_count == 0 and len(han) >= 4 and "\uff0c" in plain:
        return True
    # 中国語は外国の人名を「·」（U+00B7）で区切る。日本語は「・」（カタカナの中黒）を使う。
    # （短い名前は公式の日本語訳にも「昌林·林格」のような例があるので、漢字8字より長いときだけ）
    if kana_count == 0 and len(han) > 8 and re.search(r'[\u4e00-\u9fff]\u00b7[\u4e00-\u9fff]', plain):
        return True
    return kana_count == 0 and len(han) >= 6 and bool(re.search(
        r'们|這|这|吗|呢|吧|卻|从|從|于|於|让|讓|给|很|已经|已經|正在|能够|能夠|因为|因為|虽然|雖然|但是|之后|之後|这些|這些|那些|可以|如果',
        plain,
    ))


def unusable_translation(original: str, translated: str, source_lang: str,
                         target_lang: str = DEFAULT_TARGET_LANG) -> bool:
    """翻訳・キャッシュ・QA・自動修復で「訳として使えない」か。未翻訳に加え、翻訳先が日本語なら中国語の訳も弾く（v0.11.81）。

    Mod 調査（日本語化Modの欠損の判定）は looks_untranslated のままにし、調査の結果は変えない。
    """
    if looks_untranslated(original, translated, source_lang, target_lang):
        return True
    return (target_lang or DEFAULT_TARGET_LANG) == DEFAULT_TARGET_LANG and looks_like_chinese_in_japanese(translated)


def unusable_japanese_translation(original: str, translated: str, source_lang: str) -> bool:
    return unusable_translation(original, translated, source_lang, DEFAULT_TARGET_LANG)


def foreign_in_output(value: str, target_lang: str = DEFAULT_TARGET_LANG) -> bool:
    """原文の無い訳（修復モード・QA）に、ほかの言語が残っていないか。日本語なら中国語も見る。"""
    if looks_foreign_in_target(value, target_lang):
        return True
    return (target_lang or DEFAULT_TARGET_LANG) == DEFAULT_TARGET_LANG and looks_like_chinese_in_japanese(value)


def foreign_in_japanese_output(value: str) -> bool:
    return foreign_in_output(value, DEFAULT_TARGET_LANG)


def looks_foreign_in_target(value: str, target_lang: str) -> bool:
    if target_lang != "japanese":
        # ラテン文字の言語どうしは文字の種類で見分けられないので判定しない（誤検出を避ける）。
        script = target_language_script(target_lang)
        if script == "latin":
            return False
        plain = PROTECT_RE.sub('', value).strip()
        if not plain or _SCRIPT_RES[script].search(plain):
            return False
        if script != "han" and len(_SCRIPT_RES["han"].findall(plain)) >= 2:
            return True
        return _english_residue(plain)
    plain = PROTECT_RE.sub('', value).strip()
    if not plain or re.search(r'[\u3040-\u30ff\u4e00-\u9fff]', plain):
        return False
    words = re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", plain)
    letters = ''.join(words)
    if not words or len(letters) < 4:
        return False
    if len(words) == 1 and words[0].isupper() and len(words[0]) <= 6:
        return False
    return len(words) >= 2 or (len(words[0]) >= 4 and any(c.islower() for c in words[0]))


def _looks_like_untranslated_chinese_sentence(text: str) -> bool:
    """Conservatively detect an unchanged Simplified-Chinese sentence.

    Short Han-only labels are valid Japanese surprisingly often (皇帝, 西域, 王朝,
    都護府, ...), so exact source/target equality alone must not make them an error.
    We only flag stronger Chinese-language signals or sentence-like Han strings.
    """
    plain = PROTECT_RE.sub('', text or '').strip()
    if not plain:
        return False
    # Characters/function words that are strong Simplified-Chinese signals and are
    # uncommon in normal Japanese localization text.
    han = re.findall(r'[\u4e00-\u9fff]', plain)
    if re.search(r'[这为与于个们说从对将让发里么还没并该]', plain):
        return True
    if len(han) >= 6 and re.search(r'(的|了|在|是|被|把|对|为|与|将|可以|能够|如果|因为|所以|以及)', plain):
        return True
    kana = re.findall(r'[\u3040-\u30ff]', plain)
    # Long Han-only prose is much less likely to be an intentionally identical
    # Japanese term.  Keep the threshold conservative to protect short labels.
    return not kana and len(han) >= 12


def looks_untranslated(original: str, translated: str, source_lang: str,
                       target_lang: str = DEFAULT_TARGET_LANG) -> bool:
    if (target_lang or DEFAULT_TARGET_LANG) != DEFAULT_TARGET_LANG:
        return _looks_untranslated_other(original, translated, source_lang, target_lang)
    if not original or not translated:
        return False
    orig = original.strip()
    trans = translated.strip()
    orig_plain = PROTECT_RE.sub('', orig).strip()
    trans_plain = PROTECT_RE.sub('', trans).strip()
    if not orig_plain:
        return False
    if orig == trans:
        if source_lang == "english":
            words = re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", orig_plain)
            if sum(len(w) for w in words) >= 4 and any(len(w) >= 4 for w in words):
                return True
        if source_lang == "simp_chinese" and _looks_like_untranslated_chinese_sentence(orig_plain):
            return True
    if source_lang == "english":
        english_chars = len(re.findall(r'[A-Za-z]', trans_plain))
        kana = len(re.findall(r'[\u3040-\u30ff]', trans_plain))
        if english_chars >= 12 and kana == 0 and re.search(r'[A-Za-z]{3,}\s+[A-Za-z]{2,}', trans_plain):
            return True
    return False


# ラテン文字の言語どうしで原文と同じ訳を「未翻訳」とみなす語数。固有名詞（Napoleon、Karl Marx など）は
# 同じ綴りのままが正しいことが多いので、文と言える長さのときだけ未翻訳にする。
LATIN_SAME_AS_SOURCE_MIN_WORDS = 4


def _looks_untranslated_other(original: str, translated: str, source_lang: str, target_lang: str) -> bool:
    """日本語以外の翻訳先の未翻訳判定。文字の種類で見分け、ラテン文字どうしは「原文と同じ」だけを見る。"""
    if not original or not translated:
        return False
    orig = original.strip()
    trans = translated.strip()
    orig_plain = PROTECT_RE.sub('', orig).strip()
    trans_plain = PROTECT_RE.sub('', trans).strip()
    if not orig_plain or not trans_plain:
        return False
    script = target_language_script(target_lang)
    if script == "latin":
        if len(_NON_LATIN_LETTER_RE.findall(trans_plain)) >= 2:
            return True
        if orig == trans:
            words = re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)?", orig_plain)
            return len(words) >= LATIN_SAME_AS_SOURCE_MIN_WORDS
        return False
    if orig == trans:
        if target_language_script(source_lang) == "latin":
            # 略語（AI・DLC・OK など）はそのままが正しいことが多い。日本語と同じ基準の「英語の語句が残っている」で判定する。
            return _english_residue(orig_plain)
        if _letters_outside_script(orig_plain, script) >= 2:
            return True
    if _SCRIPT_RES[script].search(trans_plain):
        return False
    return looks_foreign_in_target(trans, target_lang)


def _token_groups(tokens):
    # 語順で動く引数は、色・タグ・改行などをまたがない範囲で個数と種類を照合する。
    variables = []
    for token in tokens:
        if token.startswith(("$", "[")):
            variables.append(token)
        else:
            yield sorted(variables), token
            variables.clear()
    yield sorted(variables), ""


def _tokens_match(source, target):
    return source == target or list(_token_groups(source)) == list(_token_groups(target))


def _unexpected_marker(source, target):
    return ("@@" in target and
            (target.count("@@") > source.count("@@") or
             PLACEHOLDER_FALLBACK_RE.findall(target) != PLACEHOLDER_FALLBACK_RE.findall(source)))


def _requires_review(original, translated):
    # 新たに検出した不良訳を、自動再送や既存の空欄の補充につなげない。
    return ((bool(original.strip()) and not (translated or "").strip())
            or _unexpected_marker(original, translated)
            or not _tokens_match(extract_protected_tokens(original), extract_protected_tokens(translated)))


def cache_entry_is_valid(original: str, cached: str, source_lang: str,
                         target_lang: str = DEFAULT_TARGET_LANG) -> bool:
    return (not _requires_review(original, cached)
            and not unusable_translation(original, cached, source_lang, target_lang))


@lru_cache(maxsize=None)
def _glossary_term_pattern(term: str, ignorecase: bool):
    pattern = re.escape(term)
    if term[0] in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789":
        pattern = r"(?:(?<![A-Za-z0-9])|(?<=§.)|(?<=\\n))" + pattern
    if term[-1] in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz":
        pattern += r"(?:s|es|'s|’s)?(?![A-Za-z0-9])"
    elif term[-1] in "0123456789":
        pattern += r"(?![A-Za-z0-9])"
    return re.compile(pattern, re.IGNORECASE if ignorecase else 0)


def match_glossary_terms(glossary: dict, text: str, *, fold_case: bool,
                         term_meta: Optional[dict] = None) -> List[str]:
    """Match literal terms at ASCII boundaries, suppressing contained shorter hits."""
    term_meta = term_meta or {}
    folded = text.lower() if fold_case else text
    hits = {}
    for term in glossary:
        if not term:
            continue
        info = term_meta.get(term, {})
        case_sensitive = isinstance(info, dict) and info.get("case_sensitive") is True
        ignorecase = fold_case and not case_sensitive
        substring_hit = term.lower() in folded if ignorecase else term in text
        if not substring_hit:
            continue
        spans = [match.span() for match in _glossary_term_pattern(term, ignorecase).finditer(text)]
        if spans:
            hits[term] = spans
    claimed = []
    taken = set()
    for term in sorted(hits, key=len, reverse=True):
        spans = hits[term]
        if any(not any(start >= left and end <= right for left, right in claimed)
               for start, end in spans):
            taken.add(term)
            claimed.extend(spans)
    return [term for term in glossary if term in taken]


def glossary_for_prompt(glossary: dict, values: Iterable[str], max_items: int = 80,
                        term_meta: Optional[dict] = None) -> List[Tuple[str, str]]:
    hits = match_glossary_terms(glossary, "\n".join(values), fold_case=True, term_meta=term_meta)
    selected = set(sorted(hits, key=len, reverse=True)[:max(0, max_items)])
    return [(term, glossary[term]) for term in hits if term in selected]


def normalize_provider(provider: str) -> str:
    p = (provider or "Ollama").strip().lower()
    aliases = {
        "ollama": "ollama",
        "lm studio": "lmstudio", "lmstudio": "lmstudio", "lm_studio": "lmstudio",
        "openai": "openai", "openai api": "openai",
        "anthropic": "anthropic", "claude": "anthropic",
        "gemini": "gemini", "google gemini": "gemini",
        "openai compatible": "openai_compat", "openai互換": "openai_compat",
        "openai_compatible": "openai_compat", "custom": "openai_compat",
    }
    return aliases.get(p, "ollama")


def provider_display_name(provider: str) -> str:
    return {
        "ollama": "Ollama", "lmstudio": "LM Studio", "openai": "OpenAI",
        "anthropic": "Anthropic", "gemini": "Gemini",
        "openai_compat": "OpenAI Compatible",
    }[normalize_provider(provider)]


def default_url_for_provider(provider: str) -> str:
    return {
        "ollama": DEFAULT_OLLAMA_URL,
        "lmstudio": DEFAULT_LMSTUDIO_URL,
        "openai": DEFAULT_OPENAI_URL,
        "anthropic": DEFAULT_ANTHROPIC_URL,
        "gemini": DEFAULT_GEMINI_URL,
        "openai_compat": DEFAULT_OPENAI_COMPAT_URL,
    }[normalize_provider(provider)]


def env_api_key_for_provider(provider: str) -> str:
    p = normalize_provider(provider)
    names = {
        "openai": ["OPENAI_API_KEY"],
        "anthropic": ["ANTHROPIC_API_KEY"],
        "gemini": ["GEMINI_API_KEY", "GOOGLE_API_KEY"],
        # OpenAI互換の業者へ OpenAI のキー（OPENAI_API_KEY）を渡さない。
        "openai_compat": ["PLT_API_KEY"],
    }.get(p, [])
    import os
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


# 伏せは行内に限る（[ \t] だけを挟み、改行をまたがない）。authorization・api_key のような一般語は、
# 説明文や Mod のパスを消さないよう、ヘッダーの形（行頭・クォートした名前の `Name: value`、詰めた
# `Name=value`、Bearer／Basic が続く形）に絞る。x-api-key・x-goog-api-key は行内のどこでも伏せる。
_REDACT_GENERAL_NAMES = r"(?:authorization|proxy-authorization|api[-_]key)"
_REDACT_KEY_HEADER_NAMES = r"(?:x-api-key|x-goog-api-key)"
_REDACT_SCHEME = r"(?:Bearer[ \t]+|Basic[ \t]+)"
_REDACT_VALUE = r"""(?:[A-Za-z][A-Za-z0-9+.-]*://[^\s'"`<>]+|[^\s'"`,;)}\]>]+)"""
# 伏せ済みの値（`[REDACTED]`、`Bearer [REDACTED]`）は二度伏せない。
_REDACT_NOT_DONE = r"(?!(?:(?:Bearer|Basic)[ \t]+)?\[REDACTED\])"
_REDACT_QUOTED_HEADER_RE = re.compile(
    r"""(?i)((?<![\w/\\.-])["']?(?:""" + _REDACT_KEY_HEADER_NAMES + "|" + _REDACT_GENERAL_NAMES
    + r""")["']?[ \t]*[:=][ \t]*["'])""" + _REDACT_SCHEME + r"""?([^"'\r\n]+)(["'])"""
)
_REDACT_PLAIN_HEADER_RE = re.compile(
    r"(?im)(?:"
    r"(\b" + _REDACT_KEY_HEADER_NAMES + r"[ \t]*[:=][ \t]*)" + _REDACT_NOT_DONE + _REDACT_SCHEME + "?"
    r"|((?:^[ \t]*|[\"'])" + _REDACT_GENERAL_NAMES + r"[\"']?[ \t]*[:=][ \t]*)" + _REDACT_NOT_DONE + _REDACT_SCHEME + "?(?=[!-~])"
    r"|((?<![\w/\\.-])" + _REDACT_GENERAL_NAMES + r"=)" + _REDACT_NOT_DONE + _REDACT_SCHEME + "?(?=[!-~])"
    r"|(\b" + _REDACT_GENERAL_NAMES + r"[ \t]*[:=][ \t]*)" + _REDACT_NOT_DONE + _REDACT_SCHEME
    # 行の途中でも、値が鍵らしい形（16 字以上で数字・-・_ を含む）なら伏せる。
    + r"|((?<![\w/\\.-])" + _REDACT_GENERAL_NAMES + r"[ \t]*[:=][ \t]*)(?=[A-Za-z0-9._~+/=-]{16})(?=[A-Za-z.~+/=]*[0-9_-])"
    r")" + _REDACT_VALUE
)
# http.client の例外文は、ヘッダー名を付けずに値の repr だけを載せる（旧版のログ・エラー報告に残る）。
# 固定ラベルの直後に引用された値は、Bearer の有無によらず丸ごと伏せる。group 2 は開き引用符の前の `\`
# （JSON などに入れ子になった深さ）、group 3 は開き引用符。
_REDACT_EXCEPTION_VALUE_RE = re.compile(
    r"""((?:Invalid header value|URL can't contain control characters\.|Tunnel host can't contain control characters) )"""
    r"""b?(\\*)(['"])"""
)
_REDACT_LINE_END_RE = re.compile(r"[\r\n]")
_REDACTION_FAILED_PLACEHOLDER = "[REDACTED]"


def _redact_exception_values(text: str) -> str:
    """例外ラベルの後の引用値を伏せる。左から右へ一度だけ走査する（再帰しない）。

    閉じ引用符は「開きと同じ数のバックスラッシュが付いた最初の同じ引用符」。値の中の引用符は
    入れ子の深さごとにバックスラッシュの数が変わり、ログだけからは深さを決められない。最初に現れる
    同じ引用符のバックスラッシュの数が開きと違う（値の中のエスケープされた引用符かもしれない）とき、
    または閉じ引用符が無いときは、境界を推測せず論理行末（CRLF・CR・LF のどれか）まで伏せる。
    """
    parts = []
    pos = 0
    line_end = -1
    while True:
        match = _REDACT_EXCEPTION_VALUE_RE.search(text, pos)
        if match is None:
            break
        parts.append(text[pos:match.end(1)])
        parts.append("[REDACTED]")
        start = match.end()
        if line_end < start:
            eol = _REDACT_LINE_END_RE.search(text, start)
            line_end = eol.start() if eol else len(text)
        end = text.find(match.group(3), start, line_end)
        if end < 0:
            pos = line_end
            continue
        run = end - start - len(text[start:end].rstrip("\\"))
        pos = end + 1 if run == len(match.group(2)) else line_end
    parts.append(text[pos:])
    return "".join(parts)


_REDACT_BEARER_RE = re.compile(
    r"""(?i)(\bBearer[ \t]+)(?!\[REDACTED\])""" + _REDACT_VALUE
)
# URL の認証部（`scheme://user:pass@`、方式なしの `user:pass@host:port`・`user:pass@host/…`・`user:pass@host?…`）は、
# 正規表現の置換ではなく下の `_redact_userinfo` で左から右へ走査して伏せる。`名前+区切り` を
# 位置ごとに行末まで読み直す形の正規表現は、区切りの無い長い行で時間が長さの二乗になり、
# 長さに上限を置くと長い名前を取りこぼすため。判定の規則は次の 2 つの正規表現と同じ：
#   (?i)([a-z][a-z0-9+.-]*://)([^\s/?#@'"<>]+@)                            -> \1[REDACTED]@
#   (?<![\w.:/-])([A-Za-z0-9._~%-]+):([^\s/@'"<>]+)@(HOST_TAIL)            -> [REDACTED]@\3
_USERINFO_RUN_RE = re.compile(r"""[^\s/@'"<>]+""")
_USERINFO_SCHEME_RUN_RE = re.compile(r"""[^\s/?#@'"<>]+""")
_USERINFO_DELIMS = frozenset("/@'\"<>")
_USERINFO_SCHEME_LETTER_RE = re.compile(r"(?i)[a-z]")
_USERINFO_SCHEME_CHAR_RE = re.compile(r"(?i)[a-z0-9+.-]")
_USERINFO_NAME_RUN_RE = re.compile(r"[A-Za-z0-9._~%-]+")
_USERINFO_NAME_BLOCKED_BEFORE_RE = re.compile(r"[\w.:/-]")
_USERINFO_TILDE_PERCENT_RE = re.compile(r"[~%]")
_USERINFO_HOST_TAIL_RE = re.compile(r"""[A-Za-z0-9._-]+(?::\d+(?:[/?][^\s'"`<>()\[\]{}]*)?|[/?][^\s'"`<>()\[\]{}]*)""")


def _redact_scheme_userinfo(text: str) -> str:
    """`scheme://…@` の `…` を伏せる。`://` ごとに前（方式名）と後ろ（認証部）を一度ずつ見る。"""
    parts = []
    pos = 0
    sep = text.find("://")
    while sep >= 0:
        nxt = sep + 3
        run = _USERINFO_SCHEME_RUN_RE.match(text, nxt)
        if run is not None and text.startswith("@", run.end()):
            # 方式名：`://` の直前に続く方式名の文字の中に、英字が 1 つあればよい。
            k = sep - 1
            has_scheme = False
            while k >= pos and _USERINFO_SCHEME_CHAR_RE.match(text, k):
                if _USERINFO_SCHEME_LETTER_RE.match(text, k):
                    has_scheme = True
                    break
                k -= 1
            if has_scheme:
                parts.append(text[pos:nxt])
                parts.append("[REDACTED]")
                pos = run.end()
                nxt = pos + 1
        sep = text.find("://", nxt)
    parts.append(text[pos:])
    return "".join(parts)


def _redact_schemeless_userinfo(text: str) -> str:
    """方式なしの `user:pass@host:port`・`user:pass@host/…` の `user:pass` を伏せる。

    `@` ごとに、直前の区切り（空白・`/`・`@`・引用符・`<>`、または前に処理した位置）まで戻って
    `名前:値` の形かを見る。戻る範囲は `@` ごとに重ならないので、全体で長さに比例する。
    """
    parts = []
    pos = 0
    floor = 0
    at = text.find("@")
    while at >= 0:
        nxt = at + 1
        seg = at
        while seg > floor and text[seg - 1] not in _USERINFO_DELIMS and not text[seg - 1].isspace():
            seg -= 1
        floor = nxt
        start = -1
        if text.find(":", seg, at - 1) >= 0:
            for name in _USERINFO_NAME_RUN_RE.finditer(text, seg, at - 1):
                colon = name.end()
                if colon >= at - 1 or text[colon] != ":":
                    continue
                first = name.start()
                if first == 0 or not _USERINFO_NAME_BLOCKED_BEFORE_RE.match(text, first - 1):
                    start = first
                    break
                inner = _USERINFO_TILDE_PERCENT_RE.search(text, first, colon - 1)
                if inner is not None:
                    start = inner.end()
                    break
        if start >= 0:
            tail = _USERINFO_HOST_TAIL_RE.match(text, nxt)
            if tail is not None:
                parts.append(text[pos:start])
                parts.append("[REDACTED]@")
                tail_text = tail.group()
                tail_end = tail.end()
                if "?" in tail_text:
                    core_end = tail_end
                    while core_end > nxt and text[core_end - 1] in _URL_TRAILING_DELIMS:
                        core_end -= 1
                    parts.append(_redact_url_span(text[nxt:core_end]))
                    pos = floor = nxt = core_end
                else:
                    parts.append(tail_text)
                    pos = floor = nxt = tail_end
        at = text.find("@", nxt)
    parts.append(text[pos:])
    return "".join(parts)


def _redact_userinfo(text: str) -> str:
    return _redact_schemeless_userinfo(_redact_scheme_userinfo(text))


_REDACT_INVALID_PORT_USERINFO_RE = re.compile(
    r"""(?i)(nonnumeric port:[ \t]*['"]?)([^\s'"@]+)@"""
)
SAFE_DIAGNOSTIC_URL_QUERY_KEYS = frozenset({
    "model",
    "api_version",
})
_SAFE_DIAGNOSTIC_QUERY_NAME_RE = re.compile(r"^[A-Za-z0-9._~%+-]*$")
_SAFE_DIAGNOSTIC_QUERY_VALUE_RE = re.compile(r"^[A-Za-z0-9._~%+/:-]*$")
_URL_STOP_CHARS = frozenset("'\"" + "`<>()[]{}")
_URL_TRAILING_DELIMS = frozenset(",;.")
_SCHEMELESS_LEFT_STOP = frozenset("'\"" + "`<>()[]{},;=")
_HOST_LABEL_RE = re.compile(r"^[A-Za-z0-9-]+$")
_IPV6_LITERAL_CHAR_RE = re.compile(r"^[0-9A-Fa-f:.]+$")


def is_safe_diagnostic_query_param(name: str) -> bool:
    if not isinstance(name, str):
        return False
    norm = name.strip().lower().replace("-", "_")
    return norm in SAFE_DIAGNOSTIC_URL_QUERY_KEYS


def _redact_plain_and_headers(text: str) -> str:
    if not text:
        return text
    out = _REDACT_QUOTED_HEADER_RE.sub(r"\1[REDACTED]\3", text)
    out = _REDACT_PLAIN_HEADER_RE.sub(lambda m: next(g for g in m.groups() if g is not None) + "[REDACTED]", out)
    out = _REDACT_BEARER_RE.sub(r"\1[REDACTED]", out)
    out = _redact_userinfo(out)
    out = _REDACT_INVALID_PORT_USERINFO_RE.sub(r"\1[REDACTED]@", out)
    return out


def _redact_url_span(url_core: str) -> str:
    """Drop #fragment first, then apply query allowlist (head redaction already ran on full text)."""
    before_hash = url_core.split("#", 1)[0]
    if "?" not in before_hash:
        return before_hash
    head, query_raw = before_hash.split("?", 1)
    redacted_items = []
    for item in query_raw.split("&"):
        if not item:
            redacted_items.append("")
        elif "=" in item:
            k, v = item.split("=", 1)
            if not _SAFE_DIAGNOSTIC_QUERY_NAME_RE.fullmatch(k):
                redacted_items.append("REDACTED")
            elif is_safe_diagnostic_query_param(urllib.parse.unquote_plus(k)) and _SAFE_DIAGNOSTIC_QUERY_VALUE_RE.fullmatch(v):
                redacted_items.append(f"{k}={v}")
            else:
                redacted_items.append(f"{k}=REDACTED")
        else:
            redacted_items.append("REDACTED")
    return f"{head}?{'&'.join(redacted_items)}"


def _scan_authority_bracket(text: str, start: int, n: int) -> int:
    """If text[start] == '[', advance past matching ']' when valid authority bracket; else return start."""
    if start >= n or text[start] != "[":
        return start
    j = start + 1
    while j < n:
        ch = text[j]
        if ch == "]":
            return j + 1
        if ch.isspace() or ch in "/?#" or ch in _URL_STOP_CHARS:
            return start
        j += 1
    return start


def _is_valid_port_digits(port: str) -> bool:
    return port.isascii() and port.isdigit() and 1 <= len(port) <= 5 and 1 <= int(port) <= 65535


def _is_ipv4_literal(host: str) -> bool:
    labels = host.split(".")
    return len(labels) == 4 and all(
        lbl.isascii() and lbl.isdigit() and 1 <= len(lbl) <= 3 and 0 <= int(lbl) <= 255
        for lbl in labels
    )


def _is_schemeless_host_port(host_port: str) -> bool:
    """Return True when host_port looks like a concrete endpoint host (FQDN, IPv4/IPv6, localhost, or host:port)."""
    if not host_port or len(host_port) > 259:
        return False
    if host_port.startswith("["):
        close = host_port.find("]")
        if close < 3:
            return False
        inner = host_port[1:close]
        if inner.count(":") < 2 or not _IPV6_LITERAL_CHAR_RE.fullmatch(inner):
            return False
        if "." in inner:
            prefix, tail = inner.rsplit(":", 1)
            if "." in prefix or not _is_ipv4_literal(tail):
                return False
        rest = host_port[close + 1 :]
        if not rest:
            return True
        return rest.startswith(":") and _is_valid_port_digits(rest[1:])
    if ":" in host_port:
        host, port = host_port.rsplit(":", 1)
        if ":" in host or not _is_valid_port_digits(port):
            return False
        has_port = True
    else:
        host = host_port
        has_port = False
    if host.endswith("."):
        if host.endswith(".."):
            return False
        trimmed = host[:-1]
        if trimmed.lower() == "localhost" or "." in trimmed:
            host = trimmed
        else:
            return False
    if not host or len(host) > 253:
        return False
    if host.lower() == "localhost":
        return True
    if "." in host:
        if _is_ipv4_literal(host):
            return True
        labels = host.split(".")
        tld = labels[-1]
        tld_ok = (tld.isascii() and tld.isalpha() and len(tld) >= 2) or (
            tld.lower().startswith("xn--")
            and len(tld) >= 6
            and not tld.endswith("-")
            and _HOST_LABEL_RE.fullmatch(tld[4:]) is not None
        )
        if not tld_ok:
            return False
        return all(
            1 <= len(lbl) <= 63
            and not lbl.startswith("-")
            and not lbl.endswith("-")
            and _HOST_LABEL_RE.fullmatch(lbl) is not None
            for lbl in labels
        )
    if not has_port:
        return False
    return (
        1 <= len(host) <= 63
        and not host.startswith("-")
        and not host.endswith("-")
        and _HOST_LABEL_RE.fullmatch(host) is not None
        and any(("a" <= ch <= "z") or ("A" <= ch <= "Z") for ch in host)
    )


def _is_schemeless_left_boundary(ch: str) -> bool:
    code = ord(ch)
    return code < 0x21 or code > 0x7E or ch in _SCHEMELESS_LEFT_STOP


def _resolve_schemeless_start(text: str, start: int, q: int) -> int:
    """Validate candidate head text[start:q] and return URL start index (stripping optional label:), or -1."""
    head = text[start:q]
    if not head or head.startswith("///") or (head.startswith("/") and not head.startswith("//")):
        return -1
    is_proto_rel = head.startswith("//")
    base_offset = start + 2 if is_proto_rel else start
    host_and_path = head[2:] if is_proto_rel else head
    authority = host_and_path.split("/", 1)[0]
    if not authority or "@" in authority:
        return -1
    if _is_schemeless_host_port(authority):
        return start
    if is_proto_rel or ":" not in authority:
        return -1
    c1 = authority.rfind(":")
    cand1 = authority[c1 + 1 :]
    if _is_schemeless_host_port(cand1):
        return base_offset + c1 + 1
    if _is_valid_port_digits(cand1):
        c2 = authority.rfind(":", 0, c1)
        if c2 >= 0 and _is_schemeless_host_port(authority[c2 + 1 :]):
            return base_offset + c2 + 1
    return -1


def _split_url_spans(text: str) -> list[tuple[bool, str]]:
    """Split text into [(is_url, segment), ...] for scheme:// and schemeless host?query URLs in one O(n) pass."""
    if "://" not in text and "?" not in text:
        return [(False, text)]
    segments: list[tuple[bool, str]] = []
    pos = 0
    scan_floor = 0
    n = len(text)
    sep = text.find("://", 0)
    q = text.find("?", 0)
    while sep >= 0 or q >= 0:
        if sep >= 0 and (q < 0 or sep < q):
            k = sep - 1
            first_letter = -1
            while k >= scan_floor and _USERINFO_SCHEME_CHAR_RE.match(text, k):
                if _USERINFO_SCHEME_LETTER_RE.match(text, k):
                    first_letter = k
                k -= 1
            if first_letter >= 0:
                end = sep + 3
                end = _scan_authority_bracket(text, end, n)
                if end < n and text[end] == "@":
                    after_at = _scan_authority_bracket(text, end + 1, n)
                    if after_at > end + 1:
                        end = after_at
                while end < n:
                    ch = text[end]
                    if ch.isspace():
                        break
                    if ch == "[" and text.startswith("[REDACTED]", end):
                        end += 10
                        continue
                    if ch in _URL_STOP_CHARS:
                        break
                    end += 1
                core_end = end
                while core_end > sep + 3 and text[core_end - 1] in _URL_TRAILING_DELIMS:
                    core_end -= 1
                if first_letter > pos:
                    segments.append((False, text[pos:first_letter]))
                segments.append((True, text[first_letter:core_end]))
                pos = scan_floor = core_end
                sep = text.find("://", pos)
                if 0 <= q < pos:
                    q = text.find("?", pos)
            else:
                scan_floor = sep + 1
                sep = text.find("://", sep + 3)
            continue

        if q + 1 >= n:
            break
        ch1 = text[q + 1]
        if (
            ch1.isspace()
            or not (0x21 <= ord(ch1) <= 0x7E)
            or (ch1 in _URL_STOP_CHARS and not (ch1 == "[" and text.startswith("[REDACTED]", q + 1)))
        ):
            scan_floor = q + 1
            q = text.find("?", scan_floor)
            continue

        start = q
        while start > scan_floor:
            ch = text[start - 1]
            if ch == "]":
                if start < n and text[start] in ":/?":
                    k = start - 2
                    colons = 0
                    while k >= scan_floor and text[k] in "0123456789ABCDEFabcdef:.":
                        if text[k] == ":":
                            colons += 1
                        k -= 1
                    if colons >= 2 and k >= scan_floor and text[k] == "[":
                        if k == scan_floor or _is_schemeless_left_boundary(text[k - 1]) or text[k - 1] == ":":
                            start = k
                            break
                        if (
                            k >= scan_floor + 2
                            and text[k - 2 : k] == "//"
                            and (k - 2 == scan_floor or _is_schemeless_left_boundary(text[k - 3]))
                        ):
                            start = k - 2
                            break
                break
            if _is_schemeless_left_boundary(ch):
                break
            start -= 1

        url_start = _resolve_schemeless_start(text, start, q) if start < q else -1
        if url_start < 0:
            scan_floor = q + 1
            q = text.find("?", scan_floor)
            continue

        end = q + 1
        while end < n:
            ch = text[end]
            if ch.isspace():
                break
            if ch == "[" and text.startswith("[REDACTED]", end):
                end += 10
                continue
            if ch in _URL_STOP_CHARS:
                break
            end += 1
        core_end = end
        while core_end > q + 1 and text[core_end - 1] in _URL_TRAILING_DELIMS:
            core_end -= 1
        if core_end <= q + 1 or all(ch in "?!" for ch in text[q + 1 : core_end]):
            scan_floor = end
            q = text.find("?", scan_floor)
            if 0 <= sep < scan_floor:
                sep = text.find("://", scan_floor)
            continue

        if url_start > pos:
            segments.append((False, text[pos:url_start]))
        segments.append((True, text[url_start:core_end]))
        pos = scan_floor = core_end
        q = text.find("?", pos)
        if 0 <= sep < pos:
            sep = text.find("://", pos)

    if pos < n:
        segments.append((False, text[pos:]))
    return segments


def redact_sensitive_text(text: str) -> str:
    """Redact Bearer tokens, API-key header values, URL userinfo, and non-allowlisted URL queries."""
    if not isinstance(text, str) or not text:
        return text
    out = _redact_exception_values(text)
    out = _redact_plain_and_headers(out)
    segments = _split_url_spans(out)
    if len(segments) == 1 and not segments[0][0]:
        return segments[0][1]
    return "".join(_redact_url_span(seg) if is_url else seg for is_url, seg in segments)


def redact_sensitive_obj(obj):
    """Recursively apply redact_sensitive_text to string values in dicts and lists."""
    if isinstance(obj, str):
        try:
            return redact_sensitive_text(obj)
        except Exception:
            # 伏せに失敗した値は、元の値を残さず固定の伏せ字にして保存を続ける。
            return _REDACTION_FAILED_PLACEHOLDER
    if isinstance(obj, dict):
        return {k: redact_sensitive_obj(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_sensitive_obj(item) for item in obj]
    return obj


def _contains_control_chars(value: str) -> bool:
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)


def _headers_for_provider(provider: str, api_key: str = "") -> dict:
    p = normalize_provider(provider)
    key = (api_key or env_api_key_for_provider(provider)).strip()
    if p in {"openai", "openai_compat", "anthropic", "gemini"} and key and _contains_control_chars(key):
        raise ValueError(i18n.t("u9.api_key_control_chars"))
    headers = {"Content-Type": "application/json"}
    if p in {"openai", "openai_compat"} and key:
        headers["Authorization"] = f"Bearer {key}"
    elif p == "anthropic":
        if key:
            headers["x-api-key"] = key
        headers["anthropic-version"] = "2023-06-01"
    elif p == "gemini" and key:
        headers["x-goog-api-key"] = key
    return headers


def _is_local_llm_host(host: str) -> bool:
    """localhost・ループバック・LAN内のアドレスならTrue。"""
    import ipaddress
    h = (host or "").strip().strip("[]").lower()
    if h in {"localhost", "0.0.0.0"} or h.endswith(".localhost") or h.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_unspecified


_API_KEY_HEADERS = ("authorization", "x-api-key", "x-goog-api-key")
SAFE_CHECKPOINT_RUNTIME_KEYS = (
    "provider",
    "model",
    "preset",
    "dual_source",
    "batch_size",
    "workers",
)


class _NoCrossOriginKeyRedirect(urllib.request.HTTPRedirectHandler):
    """リダイレクト先が別の相手（方式・ホスト・ポートのどれかが違う）なら、API キーの見出しを外す。

    urllib は既定でリダイレクト先にも同じ見出しを付けるため、キーが別のサーバーへ渡ってしまう。
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is None:
            return None
        old_u = urllib.parse.urlsplit(req.full_url)
        new_u = urllib.parse.urlsplit(new.full_url)
        same_origin = (old_u.scheme, old_u.hostname, old_u.port) == (new_u.scheme, new_u.hostname, new_u.port)
        if not same_origin:
            for name in list(new.headers):
                if name.lower() in _API_KEY_HEADERS:
                    del new.headers[name]
        return new


_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoCrossOriginKeyRedirect())
_DEFAULT_OPENER = urllib.request.build_opener(_NoCrossOriginKeyRedirect())


def _urlopen(req: urllib.request.Request, timeout: float):
    """ローカル/LAN内のLLMサーバーへはシステムや環境変数のプロキシを経由しない。

    Windows/macOSのシステムプロキシやHTTP_PROXYが設定されていると、urllibは
    localhost宛てでもプロキシへ送るため、起動中のOllama/LM Studioへ接続できなくなる。
    """
    host = urllib.parse.urlsplit(req.full_url).hostname or ""
    opener = _NO_PROXY_OPENER if _is_local_llm_host(host) else _DEFAULT_OPENER
    try:
        return opener.open(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        # 認証値の一部や符号化した値も含み得るので、相手の理由文は使わない。
        if any(name.lower() in _API_KEY_HEADERS for name, _ in req.header_items()):
            exc.msg = http.client.responses.get(exc.code, "HTTP error")
        raise
    except (OSError, http.client.HTTPException) as exc:
        if any(name.lower() in _API_KEY_HEADERS for name, _ in req.header_items()):
            raise urllib.error.URLError(type(exc).__name__) from None
        raise


_URL_SCHEME_PREFIX_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")


def _parse_endpoint_url_parts(raw_url: str) -> tuple[bool, str, urllib.parse.SplitResult | None]:
    """Parse leading scheme, raw authority (before /, ?, #), and urlsplit result using one rule."""
    base = (raw_url or "").strip()
    if not base:
        return False, "", None
    has_scheme = bool(_URL_SCHEME_PREFIX_RE.match(base))
    if has_scheme:
        after_scheme = base.split("://", 1)[1]
        split_target = base
    elif base.startswith("//"):
        after_scheme = base[2:]
        split_target = base
    else:
        after_scheme = base
        split_target = "//" + base
    authority = re.split(r"[/?#]", after_scheme, maxsplit=1)[0]
    try:
        probe = urllib.parse.urlsplit(split_target)
    except ValueError:
        probe = None
    return has_scheme, authority, probe


def _has_forbidden_url_authority(raw_url: str) -> bool:
    """Return True when the URL authority contains userinfo, %40/%3A, whitespace, or control chars."""
    base = (raw_url or "").strip()
    if not base:
        return False
    # 通信層（urllib.request.Request）は「//」の後から最初の / ? # までを接続先として切り出し、
    # % を復号してから http.client へ渡す。入力の見た目ではなく、その復号後の形で検査する。
    _has_scheme, authority, probe = _parse_endpoint_url_parts(base)
    for netloc in (authority, probe.netloc if probe is not None else ""):
        if not netloc:
            continue
        decoded = urllib.parse.unquote(netloc)
        if (
            "@" in decoded
            or re.search(r"(?i)%(?:40|3a)", netloc)
            or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in decoded)
        ):
            return True
    return False


def validate_endpoint_url_for_save(url: str) -> str:
    """Reject endpoint URLs with userinfo or non-allowlisted query params before persisting.

    Reuses _parse_endpoint_url_parts, _has_forbidden_url_authority, and is_safe_diagnostic_query_param.
    Never exposes the rejected URL value in the raised ValueError.
    """
    raw = (url or "").strip()
    if not raw:
        return ""
    if _contains_control_chars(raw) or _has_forbidden_url_authority(raw):
        raise ValueError(i18n.t("u9.url_auth_not_allowed_on_save"))
    _has_scheme, _authority, probe = _parse_endpoint_url_parts(raw)
    if probe is not None:
        query = probe.query
    else:
        query = raw.split("?", 1)[1].split("#", 1)[0] if "?" in raw else ""
    if query:
        for part in re.split(r"[&;]", query):
            if not part:
                continue
            for key, _val in urllib.parse.parse_qsl(part, keep_blank_values=True):
                if not is_safe_diagnostic_query_param(key):
                    raise ValueError(i18n.t("u9.url_auth_not_allowed_on_save"))
    return raw


def _base_url_for_provider(provider: str, url: str) -> str:
    """入力されたAPI URLを正規化する（スキーム補完、末尾の/除去、Ollamaの/v1除去）。"""
    base = (url or "").strip() or default_url_for_provider(provider)
    if _has_forbidden_url_authority(base):
        raise ValueError(i18n.t("u9.url_userinfo_not_allowed"))
    has_scheme, _authority, probe = _parse_endpoint_url_parts(base)
    if not has_scheme:
        # 方式の無い URL は、手元・LAN内のサーバーだけ http、ほかは暗号化する https を補う。
        host = (probe.hostname if probe is not None else "") or ""
        prefix = "http://" if _is_local_llm_host(host) else "https://"
        base = prefix + (base[2:] if base.startswith("//") else base)
    base = base.rstrip('/')
    if normalize_provider(provider) == "ollama":
        for suffix in ("/v1", "/api"):
            if base.endswith(suffix):
                base = base[: -len(suffix)]
                break
    return base


def list_models(provider: str, url: str, timeout: int = 5, api_key: str = "") -> List[str]:
    p = normalize_provider(provider)
    base = _base_url_for_provider(provider, url)
    if p == "ollama":
        endpoint = base + "/api/tags"
        req = urllib.request.Request(endpoint)
        with _urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        return [m.get("name") for m in data.get("models", []) if m.get("name")]
    if p in {"lmstudio", "openai", "openai_compat"}:
        if not base.endswith('/v1') and p != "openai_compat":
            base += '/v1'
        endpoint = base + "/models"
        req = urllib.request.Request(endpoint, headers=_headers_for_provider(provider, api_key))
        with _urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        return [m.get("id") for m in data.get("data", []) if m.get("id")]
    if p == "anthropic":
        endpoint = base + "/models"
        req = urllib.request.Request(endpoint, headers=_headers_for_provider(provider, api_key))
        with _urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        return [m.get("id") for m in data.get("data", []) if m.get("id")]
    if p == "gemini":
        endpoint = base + "/models"
        req = urllib.request.Request(endpoint, headers=_headers_for_provider(provider, api_key))
        with _urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        out = []
        for m in data.get("models", []):
            name = m.get("name", "")
            methods = m.get("supportedGenerationMethods") or []
            if name and (not methods or "generateContent" in methods):
                out.append(name.split("models/", 1)[-1])
        return out
    return []

def _metric(provider: str, model: str, elapsed: float, success: bool,
            completion_tokens: Optional[int] = None,
            provider_tps: Optional[float] = None, error: str = "") -> dict:
    tps = provider_tps
    if (not tps) and completion_tokens and elapsed > 0:
        tps = completion_tokens / elapsed
    return {
        "provider": provider_display_name(provider),
        "model": model,
        "elapsed": float(elapsed),
        "success": bool(success),
        "completion_tokens": int(completion_tokens or 0),
        "tokens_per_second": float(tps or 0.0),
        "error": error,
        "timestamp": time.time(),
    }


_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)


def strip_reasoning(text: str) -> str:
    """推論モデルが本文に混ぜた思考過程（<think>…</think>）を取り除く。

    Qwen3-Thinking系はテンプレートが<think>を先に書くため、本文には閉じタグ
    だけが現れることがある。その場合は最後の</think>より後を回答とみなす。
    閉じられていない<think>は思考の途中で打ち切られたものなので空として扱う。
    """
    text = _THINK_BLOCK_RE.sub("", text or "")
    lower = text.lower()
    if "</think>" in lower:
        text = text[lower.rfind("</think>") + len("</think>"):]
    elif "<think>" in lower:
        text = text[:lower.find("<think>")]
    return text


_OLLAMA_SHOW_CACHE: Dict[Tuple[str, str], dict] = {}


def _ollama_show(base: str, model: str, timeout: float = 5) -> dict:
    """Ollamaの /api/show の結果（取得できなければ空の辞書）。モデルごとに1回だけ問い合わせる。"""
    key = (base, model)
    if key not in _OLLAMA_SHOW_CACHE:
        try:
            req = urllib.request.Request(base + "/api/show", data=json.dumps({"model": model}).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
            with _urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
            _OLLAMA_SHOW_CACHE[key] = data if isinstance(data, dict) else {}
        except Exception:
            _OLLAMA_SHOW_CACHE[key] = {}
    return _OLLAMA_SHOW_CACHE[key]


def is_thinking_only_ollama_model(base: str, model: str, timeout: float = 5) -> bool:
    """Ollamaのモデルが思考を止められないThinking専用版（例: qwen3:4b = Qwen3-4B-Thinking-2507）か。"""
    if "thinking" in (model or "").lower():
        return True
    info = _ollama_show(base, model, timeout).get("model_info") or {}
    return "thinking" in str(info.get("general.finetune") or "").lower()


_THINKING_NAME_RE = re.compile(r"thinking|qwq|(^|[/:_-])r1([._:-]|$)", re.I)

THINKING_ONLY_MARKER = "Thinking専用モデル"


def thinking_only_model_warning(provider: str, url: str, model: str) -> str:
    """翻訳に使えない（思考を止められない）推論モデルなら利用者向けの説明を返す。問題なければ空文字。"""
    p = normalize_provider(provider)
    if p not in {"ollama", "lmstudio", "openai_compat"} or not model:
        return ""
    if p == "ollama":
        thinking = is_thinking_only_ollama_model(_base_url_for_provider(provider, url), model)
    else:
        thinking = bool(_THINKING_NAME_RE.search(model))
    if not thinking:
        return ""
    return (i18n.t('u9.thinking_only_warning', model=model, marker=THINKING_ONLY_MARKER))


_EMBEDDING_NAME_RE = re.compile(r"embed", re.I)

EMBEDDING_ONLY_MARKER = "埋め込み専用モデル"


def _lmstudio_model_type(base: str, model: str, timeout: float = 5) -> str:
    """LM Studio 独自の /api/v0/models から種類（llm・vlm・embeddings）を得る。分からなければ空文字。"""
    root = base[:-3] if base.endswith("/v1") else base
    try:
        req = urllib.request.Request(root + "/api/v0/models")
        with _urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception:
        return ""
    for row in data.get("data") or []:
        if isinstance(row, dict) and row.get("id") == model:
            return str(row.get("type") or "")
    return ""


def is_embedding_only_model(provider: str, url: str, model: str) -> bool:
    """文章を生成できない埋め込み（embedding）専用モデルか。"""
    p = normalize_provider(provider)
    if _EMBEDDING_NAME_RE.search(model or ""):
        return True
    base = _base_url_for_provider(provider, url)
    if p == "ollama":
        capabilities = _ollama_show(base, model).get("capabilities") or []
        return "embedding" in capabilities and "completion" not in capabilities
    if p == "lmstudio":
        return _lmstudio_model_type(base, model) == "embeddings"
    return False


def embedding_only_model_warning(provider: str, url: str, model: str) -> str:
    """翻訳に使えない埋め込み専用モデルなら利用者向けの説明を返す。問題なければ空文字。"""
    p = normalize_provider(provider)
    if p not in {"ollama", "lmstudio", "openai_compat"} or not model:
        return ""
    if not is_embedding_only_model(provider, url, model):
        return ""
    return (i18n.t('u9.embedding_only_warning', model=model, marker=EMBEDDING_ONLY_MARKER))


def unusable_model_warning(provider: str, url: str, model: str) -> str:
    """翻訳開始前に止めるべきモデル（埋め込み専用・Thinking専用）なら説明を返す。問題なければ空文字。"""
    return (embedding_only_model_warning(provider, url, model)
            or thinking_only_model_warning(provider, url, model))


# Ollama は num_ctx を省くとサーバー側の既定値（例: 256K）でモデルを読み込み、メモリを大きく使う。
# 値が依頼ごとに変わるとモデルの読み直しが起きるので、決まった段階の中から選ぶ。
OLLAMA_NUM_CTX_STEPS = (8192, 16384, 32768)


def ollama_num_ctx(system_prompt: str, user_content: str) -> int:
    """1回の依頼に要る文脈長（入力＋同じくらいの出力＋余裕）を、段階の値に切り上げて返す。"""
    # UTF-8 の3バイトを1トークンと見積もる（日本語・中国語はほぼ1文字1トークン、英語は多めに見積もられる）。
    prompt_tokens = (len((system_prompt or "").encode("utf-8")) + len((user_content or "").encode("utf-8"))) // 3
    output_tokens = len((user_content or "").encode("utf-8")) // 3
    needed = prompt_tokens + output_tokens + 1024
    for step in OLLAMA_NUM_CTX_STEPS:
        if needed <= step:
            return step
    return OLLAMA_NUM_CTX_STEPS[-1]


REASONING_MODEL_MARKER = "考える過程に時間を使うモデル"


class ReasoningModelError(RuntimeError):
    """応答が考える過程だけで、訳が返らなかった（考える過程を止められないモデル）。再試行しても同じなので繰り返さない。"""


def reasoning_model_warning_text(model: str) -> str:
    return (i18n.t('u9.reasoning_warning', model=model, marker=REASONING_MODEL_MARKER))


# LM Studio が reasoning_effort を受け付けなかった（HTTP 400）サーバーとモデル。2回目からは送らない。
_LMSTUDIO_NO_REASONING_EFFORT: set = set()


def _response_reasoning(p: str, body: dict) -> str:
    """応答に含まれる考える過程（LM Studio・OpenAI 互換の reasoning_content、Ollama の thinking）。"""
    if p == "ollama":
        return str((body.get("message") or {}).get("thinking") or "")
    if p in {"lmstudio", "openai_compat"}:
        choices = body.get("choices") or []
        message = (choices[0] if choices else {}).get("message") or {}
        return str(message.get("reasoning_content") or message.get("reasoning") or "")
    return ""


def call_llm_raw(provider: str, url: str, model: str, user_content: str, system_prompt: str,
                 timeout: int = 300, retries: int = 5,
                 controller: Optional[TranslationController] = None,
                 temperature: float = 0.2, api_key: str = "", max_tokens: Optional[int] = None) -> str:
    """Call local or cloud LLM APIs and emit per-request performance metrics."""
    p = normalize_provider(provider)
    base = _base_url_for_provider(provider, url)
    last_err = None
    overall_start = time.perf_counter()
    activity_id = f"{threading.get_ident()}-{time.time_ns()}"
    for attempt in range(retries):
        if controller:
            controller.wait_if_paused()
            controller.notify(kind="llm_activity", state="start", activity_id=activity_id, provider=provider_display_name(provider), model=model, attempt=attempt + 1, retries=retries)
        try:
            started = time.perf_counter()
            headers = _headers_for_provider(provider, api_key)
            if p == "ollama":
                endpoint = base + "/api/chat"
                payload = {
                    "model": model,
                    "messages": [{"role": "system", "content": system_prompt},
                                 {"role": "user", "content": user_content}],
                    # 思考を切り替えられるモデル（qwen3:8bなど）は思考を止めて訳だけを返させる。
                    "stream": False, "think": False,
                    "options": {"temperature": temperature,
                                "num_ctx": ollama_num_ctx(system_prompt, user_content)},
                }
                if max_tokens:
                    payload["options"]["num_predict"] = int(max_tokens)
            elif p in {"lmstudio", "openai_compat"}:
                if p == "lmstudio" and not base.endswith('/v1'):
                    base += '/v1'
                endpoint = base + "/chat/completions"
                payload = {
                    "model": model,
                    "messages": [{"role": "system", "content": system_prompt},
                                 {"role": "user", "content": user_content}],
                    "stream": False, "temperature": temperature,
                }
                # LM Studio は reasoning_effort="none" で考える過程を止められる（qwen3.8 などで確認）。
                if p == "lmstudio" and (base, model) not in _LMSTUDIO_NO_REASONING_EFFORT:
                    payload["reasoning_effort"] = "none"
                if max_tokens:
                    payload["max_tokens"] = int(max_tokens)
            elif p == "openai":
                if not base.endswith('/v1'):
                    base += '/v1'
                endpoint = base + "/responses"
                payload = {"model": model, "instructions": system_prompt, "input": user_content}
            elif p == "anthropic":
                endpoint = base + "/messages"
                payload = {
                    "model": model, "max_tokens": 8192, "system": system_prompt,
                    "messages": [{"role": "user", "content": user_content}],
                    "temperature": temperature,
                }
            elif p == "gemini":
                endpoint = base + f"/models/{model}:generateContent"
                payload = {
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": user_content}]}],
                }
            else:
                raise RuntimeError(i18n.t('u9.unsupported_provider', provider=provider))
            req = urllib.request.Request(endpoint, data=json.dumps(payload).encode("utf-8"), headers=headers)
            try:
                with _urlopen(req, timeout=timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as http_error:
                if http_error.code != 400 or "reasoning_effort" not in payload:
                    raise
                # reasoning_effort を受け付けないサーバー・モデル。外して同じ依頼を送り直す。
                _LMSTUDIO_NO_REASONING_EFFORT.add((base, model))
                payload.pop("reasoning_effort", None)
                req = urllib.request.Request(endpoint, data=json.dumps(payload).encode("utf-8"), headers=headers)
                with _urlopen(req, timeout=timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
            elapsed = max(time.perf_counter() - started, 1e-6)
            completion_tokens = 0
            provider_tps = 0.0
            if p == "ollama":
                content = body.get("message", {}).get("content", "")
                completion_tokens = int(body.get("eval_count") or 0)
                eval_duration = float(body.get("eval_duration") or 0)
                if completion_tokens and eval_duration > 0:
                    provider_tps = completion_tokens / (eval_duration / 1_000_000_000)
            elif p in {"lmstudio", "openai_compat"}:
                choices = body.get("choices") or []
                content = (((choices[0] if choices else {}).get("message") or {}).get("content") or "")
                completion_tokens = int((body.get("usage") or {}).get("completion_tokens") or 0)
            elif p == "openai":
                content = body.get("output_text") or ""
                if not content:
                    parts = []
                    for item in body.get("output") or []:
                        for c in item.get("content") or []:
                            if c.get("type") in {"output_text", "text"} and c.get("text"):
                                parts.append(c.get("text"))
                    content = "".join(parts)
                completion_tokens = int((body.get("usage") or {}).get("output_tokens") or 0)
            elif p == "anthropic":
                content = "".join(x.get("text", "") for x in (body.get("content") or []) if x.get("type") == "text")
                completion_tokens = int((body.get("usage") or {}).get("output_tokens") or 0)
            else:  # Gemini
                candidates = body.get("candidates") or []
                parts = (((candidates[0] if candidates else {}).get("content") or {}).get("parts") or [])
                content = "".join(x.get("text", "") for x in parts if x.get("text"))
                usage = body.get("usageMetadata") or {}
                completion_tokens = int(usage.get("candidatesTokenCount") or 0)
            if (p == "ollama" and "</think>" not in (content or "").lower()
                    and is_thinking_only_ollama_model(base, model)):
                # Thinking専用モデルの本文に</think>が無いのは、思考の途中で終わった応答。
                # 思考中の「1|||…」のような行を訳として取り込まないよう空として扱う。
                content = ""
            content = strip_reasoning(content).strip().strip('`').strip()
            if not content and _response_reasoning(p, body).strip():
                raise ReasoningModelError(reasoning_model_warning_text(model))
            if not content:
                raise RuntimeError(i18n.t('u9.empty_llm_response'))
            if controller:
                # GUIへ、モデルが実際に返した生のテキストを通知する。
                # 読み取り専用のライブ確認欄で利用し、翻訳結果そのものの処理ロジックは変更しない。
                controller.notify(kind="llm_response", activity_id=activity_id, provider=provider_display_name(provider), model=model, content=content, received_at=time.time())
                controller.notify(kind="llm_metric", metric=_metric(provider, model, elapsed, True, completion_tokens, provider_tps))
                controller.notify(kind="llm_activity", state="end", activity_id=activity_id, provider=provider_display_name(provider), model=model, success=True)
            return content
        except StopRequested:
            raise
        except ReasoningModelError as e:
            # 考える過程だけが返るモデルは、何度送っても同じ。時間切れを繰り返さずにすぐ知らせる。
            if controller:
                controller.notify(kind="llm_activity", state="end", activity_id=activity_id, provider=provider_display_name(provider), model=model, success=False, error=str(e), attempt=attempt + 1, retries=retries)
                controller.notify(kind="llm_metric", metric=_metric(provider, model, max(time.perf_counter() - overall_start, 1e-6), False, error=str(e)))
            raise
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError,
                json.JSONDecodeError, ConnectionError, OSError, RuntimeError, KeyError, IndexError) as e:
            last_err = e
            warning = unusable_model_warning(provider, url, model)
            if warning:
                last_err = RuntimeError(f"{e}（{warning}）")
            if controller:
                controller.notify(kind="llm_activity", state="retry" if attempt + 1 < retries else "end", activity_id=activity_id, provider=provider_display_name(provider), model=model, success=False, error=str(last_err), attempt=attempt + 1, retries=retries)
            if attempt + 1 < retries:
                for _ in range(min(5 * (attempt + 1), 30) * 5):
                    if controller and controller.stop_event.is_set():
                        raise StopRequested()
                    time.sleep(0.2)
    elapsed = max(time.perf_counter() - overall_start, 1e-6)
    if controller:
        controller.notify(kind="llm_metric", metric=_metric(provider, model, elapsed, False, error=str(last_err)))
    raise RuntimeError(i18n.t('u9.llm_retries_failed', retries=retries, error=last_err))

def reasoning_model_probe_warning(provider: str, url: str, model: str, api_key: str = "",
                                  timeout: float = 60) -> str:
    """翻訳を始める前に短い依頼を1回送り、考える過程だけが返るモデルなら説明を返す。問題なし・確かめられないなら空文字。

    ローカルの LLM（Ollama・LM Studio・OpenAI 互換）だけを確かめる。クラウドの API には送らない（料金がかかるため）。
    """
    if normalize_provider(provider) not in {"ollama", "lmstudio", "openai_compat"} or not model:
        return ""
    try:
        call_llm_raw(provider, url, model, "0|||Hello", "Translate each line. Reply only with N|||translation.",
                     timeout=timeout, retries=1, temperature=0.0, max_tokens=64)
    except ReasoningModelError as exc:
        return str(exc)
    except Exception:
        return ""
    return ""


def benchmark_model(provider: str, url: str, model: str,
                    controller: Optional[TranslationController] = None, api_key: str = "") -> dict:
    """Run a short deterministic translation benchmark and return the observed metric."""
    captured = []
    proxy = controller
    if controller is None:
        proxy = TranslationController(progress_callback=lambda p: captured.append(p.get("metric")) if p.get("kind") == "llm_metric" else None)
    prompt = "日本語翻訳だけを返してください。説明は不要です。"
    sample = "Translate this into concise natural Japanese: The council approved the new law after a long debate."
    result = call_llm_raw(provider, url, model, sample, prompt, timeout=180, retries=1, controller=proxy, temperature=0.0, api_key=api_key)
    metric = next((x for x in reversed(captured) if x), None) if captured else None
    return {"text": result, "metric": metric or {}}


def build_system_prompt(source_lang: str, glossary: Optional[dict] = None,
                        preset: str = "General", dual_source: bool = False,
                        chinese_basis: bool = False, target_lang: str = DEFAULT_TARGET_LANG, *, extra_rules: str = "") -> str:
    if (target_lang or DEFAULT_TARGET_LANG) != DEFAULT_TARGET_LANG:
        prompt = _build_system_prompt_other(source_lang, glossary, preset, dual_source, target_lang)
        if chinese_basis and target_lang == "korean":
            prompt += _korean_chinese_basis_instructions()
        return prompt + _extra_rules_suffix(extra_rules, target_lang)
    lang_label = {"english": "英語", "simp_chinese": "簡体字中国語"}.get(source_lang, source_lang)
    preset_text = GAME_PRESETS.get(preset, GAME_PRESETS["General"])
    glossary_text = ""
    if glossary:
        pairs = [f"- {k} => {v}" for k, v in glossary.items()]
        glossary_text = "\n用語集（該当する場合はこの訳を優先）:\n" + "\n".join(pairs)
    dual_text = ""
    if dual_source:
        dual_text = f"\n各入力には英語本文の後ろに `{DUAL_SEP.strip()}` で簡体字中国語の参考訳が付く場合があります。日本語訳の意味判断には両方を参照し、英語をゲーム上の意味、中国語を制度語・固有語の参考として使ってください。参考訳中の [VAR] は出力しないでください。"
    chinese_basis_text = ""
    if chinese_basis:
        chinese_basis_text = """
この翻訳は「中国語基準翻訳」です。簡体字中国語原文の漢字語彙を訳語選定の第一基準にしてください。
- 制度名・官職名・地名・文化語・軍事語・歴史用語は、中国語原文にある漢字の意味と語構成を優先する。
- 中国語の漢字語が日本語でも自然に成立する場合は、その語を日本語の字体・表記へ整えて活用する。
- 不必要な英語風カタカナ化や音写、原文の意味から離れた意訳を避ける。
- ただし中国語の語順・助詞・文法をそのまま移さず、文章全体は自然な日本語にする。
- 簡体字は必要に応じて日本語で一般的な字体へ直す。
"""
    return f"""あなたはParadox Interactive社のゲームのローカライズ翻訳者です。
{lang_label}のゲームテキストを自然で読みやすい日本語に翻訳してください。
対象プリセット: {preset_text}

入力は複数行で、各行の先頭に `N|||` が付きます。出力も同じ番号で `N|||翻訳後のテキスト` のみを返してください。
厳守事項:
1. @@0@@ @@1@@ などのプレースホルダは絶対に変更・削除・移動しない。
2. 行数・番号を変えない。説明、注釈、Markdown、余計な空行を出さない。
3. UIラベルは簡潔に、歴史制度語・軍事語・政治語は文脈に適した日本語にする。
4. 原文のテンプレート構造や改行表現を維持する。
5. 簡体字中国語をそのまま日本語として流用せず、日本語の字体・語法に直す。
6. 原文をそのまま返さず、翻訳可能な自然言語は必ず日本語化する。{dual_text}{chinese_basis_text}{glossary_text}
""" + _extra_rules_suffix(extra_rules, target_lang)


def _korean_chinese_basis_instructions() -> str:
    return """
This is Chinese-basis translation into Korean. Use the vocabulary of the Simplified Chinese source as the primary basis for institutional, official and historical terminology.
1. If a Chinese term is intelligible as an established Korean Sino-Korean word, write its Korean reading in Hangul. Restore simplified characters to their original traditional forms before determining the reading: 经济 → 經濟 → 경제; 中央集权 → 중앙집권; 科举 → 과거; 节度使 → 절도사; 内阁 → 내각.
2. Do not write Hanja in the output. Only when identical Hangul readings would make the meaning ambiguous may you add Hanja in parentheses, for example 과거(科擧). Do this only at the first occurrence of the same term.
3. Do not overuse Sino-Korean words. Prefer ordinary Korean native words or loanwords where established: 坦克 → 탱크 (not 탄극); 咖啡 → 커피; 沙发 → 소파. Never invent Sino-Korean words that Korean readers would not understand.
4. Do not derive Korean terms through Japanese readings or Japanese-style Sino-Korean coinages. Use terms ordinarily used in Korean.
5. Use natural Korean word order, particles and sentence structure. Do not copy Chinese syntax.
6. For Chinese and Korean personal and place names, use the Korean reading of the Hanja: 李鸿章 → 이홍장. Prefer an established local-pronunciation form where customary in Korean: 北京 → 베이징. For other foreign proper names, use conventional Korean loanword spelling.
Glossary translations have the highest priority and override these terminology preferences wherever applicable.
"""


def _build_system_prompt_other(source_lang: str, glossary: Optional[dict], preset: str,
                               dual_source: bool, target_lang: str) -> str:
    """日本語以外の翻訳先の指示文（英語で書いたテンプレート）。"""
    source_name = target_language_name(source_lang)
    target_name = target_language_name(target_lang)
    preset_text = GAME_PRESETS_EN.get(preset, GAME_PRESETS_EN["General"])
    style = _TARGET_STYLE_NOTES.get(target_lang, "")
    style_text = f"\n7. {style}" if style else ""
    glossary_text = ""
    if glossary:
        pairs = [f"- {k} => {v}" for k, v in glossary.items()]
        glossary_text = "\nGlossary (use these translations where they apply):\n" + "\n".join(pairs)
    dual_text = ""
    if dual_source and target_lang != "simp_chinese":
        dual_text = (f"\nSome inputs have a Simplified Chinese reference translation after `{DUAL_SEP.strip()}`. "
                     "Use the English text for the in-game meaning and the Chinese reference for institutional terms "
                     f"and proper names. Do not output [VAR] from the reference.")
    return f"""You are a professional localizer for Paradox Interactive games.
Translate the {source_name} game text into natural, readable {target_name}.
Game context: {preset_text}

Each input line starts with `N|||`. Reply only with lines in the form `N|||translated text`, using the same numbers.
Rules:
1. Never change, delete or move placeholders such as @@0@@ @@1@@.
2. Keep the number of lines and the numbering. No explanations, notes, Markdown or extra blank lines.
3. Keep UI labels short. Use historical, military and political terms that fit the context in {target_name}.
4. Keep the template structure and line-break markers of the source.
5. Do not return the source text unchanged. Translate all natural-language text into {target_name}; proper names may stay as they are when that is usual in {target_name}.
6. Output {target_name} only.{style_text}{dual_text}{glossary_text}
"""


def call_ollama_raw(url: str, model: str, user_content: str, system_prompt: str,
                    timeout: int = 300, retries: int = 5,
                    controller: Optional[TranslationController] = None) -> str:
    """Backward-compatible Ollama wrapper."""
    return call_llm_raw("Ollama", url, model, user_content, system_prompt, timeout, retries, controller)

def translate_batch(url: str, model: str, jobs: list, source_lang: str,
                    glossary: Optional[dict] = None, preset: str = "General",
                    dual_source: bool = False,
                    controller: Optional[TranslationController] = None,
                    provider: str = "Ollama", api_key: str = "",
                    chinese_basis: bool = False, target_lang: str = DEFAULT_TARGET_LANG, *, extra_rules: str = "", term_meta: Optional[dict] = None) -> List[str]:
    if not jobs:
        return []
    if target_lang in {"english", "simp_chinese"}:
        dual_source = False  # 翻訳先そのものを参考訳として渡さない
    selected_glossary = dict(glossary_for_prompt(glossary or {}, [j["value"] for j in jobs], term_meta=term_meta))
    prompt = build_system_prompt(source_lang, selected_glossary, preset, dual_source, chinese_basis,
                                 target_lang=target_lang, extra_rules=extra_rules)
    lines = []
    for i, j in enumerate(jobs):
        text = j["protected"]
        if dual_source and j.get("zh_ref"):
            ref = PROTECT_RE.sub('[VAR]', j["zh_ref"]).replace("\n", " ")
            text += DUAL_SEP + ref
        lines.append(f"{i}{BATCH_LINE_SEP}{text}")
    raw = call_llm_raw(provider, url, model, "\n".join(lines), prompt, controller=controller, api_key=api_key)
    result = [None] * len(jobs)
    for line in raw.splitlines():
        if BATCH_LINE_SEP not in line:
            continue
        idx_str, _, translated = line.partition(BATCH_LINE_SEP)
        if idx_str.strip().isdigit():
            idx = int(idx_str.strip())
            if 0 <= idx < len(result):
                result[idx] = translated
    # 欠番を原文で埋めると、短い語では「同じ綴りの正しい訳」と区別できない。
    return [value or "" for value in result]


def detect_source_lang(path: Path, first_lines: list) -> str:
    name = path.name.lower()
    for lang in KNOWN_SOURCE_LANGS:
        if f"_l_{lang}" in name or name == f"l_{lang}.yml":
            return lang
    for line in first_lines[:5]:
        m = HEADER_PATTERN.match(line)
        if m:
            return m.group("lang")
    return "english"


@dataclass(frozen=True)
class _LocalizationRow:
    prefix: re.Match
    value: str
    trailing: str
    uncertain: bool = False

    def group(self, name):
        if name == "value":
            return self.value
        if name == "trailing":
            return self.trailing
        return self.prefix.group(name)


def parse_line(line: str):
    prefix = LINE_PREFIX.match(line)
    if not prefix:
        return None
    parsed = _scan_localization_value(line, prefix.end())
    return _LocalizationRow(prefix, *parsed) if parsed is not None else None


def localization_lines(text: str, *, keepends=False):
    """Only CR, LF and CRLF separate physical localization rows."""
    rows = io.StringIO(text, newline="")
    if keepends:
        return list(rows)
    return [line.rstrip("\r\n") for line in rows]


@dataclass
class _LocalizationScan:
    rows: list
    invalid_rows: list

    def require_complete(self, path):
        if self.invalid_rows:
            raise ValueError(invalid_source_message(path, self.invalid_rows))
        return self.rows

    def entries(self):
        return {m.group("key").strip(): m.group("value") for m in self.rows if m}


def scan_localization_lines(lines, *, allow_notes=False):
    """読めない行と、翻訳対象ではない行を区別し、物理行番号を保持する。"""
    rows, invalid = [], []
    for number, line in enumerate(lines, 1):
        content = line.partition("#")[0].strip()
        row = None
        if content and not HEADER_PATTERN.fullmatch(content):
            row = parse_line(line)
            # キー区切りも引用符もない独立行は、読み取り・補完時に原形を保持。
            # 診断修復ではこの行も不明とし、削除根拠に使わない。
            if not row and (not allow_notes or ":" in content or '"' in content):
                invalid.append(number)
        rows.append(row)
    return _LocalizationScan(rows, invalid)


def parse_localization_file(path: Path, *, allow_notes=True) -> Tuple[str, Dict[str, str], List[str]]:
    lines = localization_lines(read_localization_text(path))
    scan = scan_localization_lines(lines, allow_notes=allow_notes)
    scan.require_complete(path)
    if not allow_notes:
        require_no_review(path)
        ambiguous = [i for i, r in enumerate(scan.rows, 1) if r and r.uncertain]
        if ambiguous:
            raise ValueError(invalid_source_message(path, ambiguous))
    return detect_source_lang(path, lines), scan.entries(), lines


REVIEW_SUFFIX = ".review.json"


def _review_path(path):
    return Path(str(path) + REVIEW_SUFFIX)


def read_review(path):
    marker = _review_path(path)
    if not marker.exists():
        return {}
    doc = load_json(marker, None)
    if isinstance(doc, dict) and doc.get("version") == 1:
        if doc.get("state") == "accepted":
            return {}
        rows = doc.get("rows")
        if rows and isinstance(rows, list) and all(isinstance(r, dict) and "key" in r for r in rows):
            return doc
    # A damaged pending file must never grant permission to overwrite.
    return {"blocked": True, "rows": []}


def _fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path and path.exists() else None


def _mod_target(source, target_lang, lang=None):
    for folder in source.parents:
        if folder.name.lower() in {"localization", "localisation"}:
            lang = lang or detect_source_lang(source, localization_lines(read_localization_text(source))[:5])
            return folder / remap_rel_dir(source.parent.relative_to(folder), target_lang) / rename_for_target(source, target_lang, lang)
    return None


def _existing_values(path, target_lang, *, allow_notes=False):
    if not path or not path.exists():
        return {}, False
    try:
        lines = localization_lines(read_localization_text(path))
        scan = scan_localization_lines(lines, allow_notes=allow_notes)
        entries = scan.entries()
        unsafe = (bool(scan.invalid_rows) or not entries or len(entries) != sum(bool(m) for m in scan.rows)
                  or detect_source_lang(path, lines) != target_lang)
        return entries, unsafe
    except (ValueError, UnicodeError, OSError):
        return {}, True


def unsafe_replacement(proposed, *existing):
    """Never publish an empty translation or silently lose at least half the rows."""
    return not proposed or any(len(proposed) * 2 <= len(prior) for prior in existing)


def needs_quote_review(row, previous=None):
    # An apparent final quote can also be the last quote in the dialogue.
    if row.uncertain or not previous:
        return row.uncertain
    # Whitespace before the lost delimiter is now part of the suffix.
    original = row.value + '"'
    return (previous == text_hash(original)
            or bool(row.trailing and previous == text_hash(original + row.trailing.partition("#")[0])))


def _stage_review(source, target, lang, rows, proposal, previous, failed, snapshot):
    prior = read_review(target)
    mod = _mod_target(source, lang)
    old, unsafe = _existing_values(target, lang)
    installed, mod_unsafe = _existing_values(mod, lang)
    proposed = scan_localization_lines(localization_lines(proposal.lstrip("\ufeff")))
    new = proposed.entries()
    held = {r["key"] for r in prior.get("rows", [])}
    decisions = []
    for number, row in enumerate(rows, 1):
        if not row:
            continue
        key = row.group("key").strip()
        if key in held or needs_quote_review(row, previous.get(key)):
            decisions.append(dict(key=key, line=number, source=row.value, old=old.get(key),
                                  installed=installed.get(key), new=new.get(key)))
    damaged = (unsafe or mod_unsafe or bool(proposed.invalid_rows)
               or len(new) != sum(bool(row) for row in proposed.rows)
               or unsafe_replacement(new, old, installed))
    # A file-level rejection has no user decision to carry forward. Recheck it
    # from scratch, leaving its marker in place until a successful commit.
    recheck = prior.get("file_guard") and prior.get("rows") == [{"key": "", "line": 0}]
    if not decisions and (not prior or recheck) and not damaged:
        return 0
    blocked = (damaged or failed or
               len(new) != sum(bool(row) for row in rows) or not (old.keys() | installed.keys() | held) <= new.keys()
               or not decisions or snapshot != _fingerprint(source))
    file_guard = not decisions and (not prior or bool(recheck))
    if not decisions:
        decisions = [{"key": "", "line": 0}]
    if blocked:
        print(f"{target} — " + i18n.t("review.blocked"))
    expected = _fingerprint(target)
    if expected is None and not blocked:
        expected = hashlib.sha256(proposal.encode("utf-8")).hexdigest()
    save_json(_review_path(target), dict(version=1, state="pending", rows=decisions,
              blocked=blocked, file_guard=file_guard, proposal=proposal, target_hash=expected, source_hash=snapshot,
              source_name=source.name, lang=lang, mod_hash=_fingerprint(mod)))
    # Persist the gate before exposing even a brand new translation to bulk copy.
    if expected and not blocked and not target.exists():
        _replace_translation(target, text=proposal)
    return len(decisions)


@translation_write()
def accept_review(target, doc, key, *, source):
    """Approve one displayed row only. Apply a file after its last explicit decision."""
    if (not doc or doc.get("blocked") or doc != read_review(target)
            or target.is_symlink() or doc["target_hash"] != _fingerprint(target)
            or doc["source_hash"] != _fingerprint(source)
            or doc["mod_hash"] != _fingerprint(_mod_target(source, doc["lang"]))
            or sum(r["key"] == key for r in doc["rows"]) != 1):
        raise ValueError(i18n.t("review.blocked"))
    remaining = [r for r in doc["rows"] if r["key"] != key]
    if remaining:
        save_json(_review_path(target), {**doc, "rows": remaining})
        return
    _replace_translation(target, text=doc["proposal"], mod=_mod_label(source))
    save_json(_review_path(target), {"version": 1, "state": "accepted"})


def require_no_review(path):
    if read_review(path):
        raise ValueError(i18n.t("review.blocked") + " " + str(path))


def is_appledouble(path: Path) -> bool:
    if not path.name.startswith("._"):
        return False
    try:
        with path.open("rb") as stream:
            return stream.read(4) == bytes.fromhex("00051607")
    except OSError:
        return False


RESTORE_STAGE_PREFIX = ".plt-restore-"
# tempfile.mkdtemp suffix, including the retained copy inside a full backup.
_restore_stage_name = re.compile(
    r"(?:retained-)?" + re.escape(RESTORE_STAGE_PREFIX) + r"[a-z0-9_]{8}", re.IGNORECASE | re.ASCII
).fullmatch


_restore_skip_report = ContextVar("restore_skip_report", default=None)


@contextmanager
def report_restore_skips(report):
    token = _restore_skip_report.set((set(), report))
    try:
        yield
    finally:
        _restore_skip_report.reset(token)


def _is_restore_stage(path: Path) -> bool:
    if not _restore_stage_name(path.name) or not path.is_dir():
        return False
    # Full restores stage directories. Legacy partial restores stage numbered files.
    if not any((child.name == "new" and child.is_dir())
               or re.fullmatch(r"old-[0-9]+", child.name)
               or (re.fullmatch(r"new-[0-9]+", child.name) and child.is_file())
               for child in path.iterdir()):
        return False
    reporting = _restore_skip_report.get()
    if reporting:
        seen, report = reporting
        if path not in seen:
            seen.add(path)
            report(path)
    return True


def _in_restore_stage(path: Path) -> bool:
    return any(_is_restore_stage(folder) for folder in (path, *path.parents))


def gather_yml_files(input_path: Path, exclude_lang_dir: Optional[str] = None):
    if _in_restore_stage(input_path):
        return []
    view = _source_view.get()
    if view is not None and input_path == view.root:
        return [p for p in view.files if p == input_path or not exclude_lang_dir
                or exclude_lang_dir.lower() not in [part.lower() for part in p.parts]]
    if input_path.is_file():
        return [] if is_appledouble(input_path) else [input_path]
    files = []
    for folder, dirs, names in os.walk(input_path):
        # Do not enter pending, interrupted or retained restore trees.
        dirs[:] = [name for name in dirs if not _is_restore_stage(Path(folder) / name)]
        for name in names:
            if not os.path.normcase(name).endswith(".yml"):
                continue
            p = Path(folder) / name
            if "__MACOSX" in p.parts or is_appledouble(p):
                continue
            if exclude_lang_dir and exclude_lang_dir.lower() in [x.lower() for x in p.parts]:
                continue
            files.append(p)
    return sorted(files)




# ---------------------------------------------------------------------------
# Lightweight live localization monitoring
# ---------------------------------------------------------------------------

def localization_file_stats(root: Path) -> dict:
    """Return a cheap snapshot (mtime_ns, size) for YAML files under root.

    This intentionally does not parse file contents, so an idle live monitor only
    performs directory/stat checks. Full parsing is done only when this snapshot
    changes.
    """
    root = Path(root)
    files = gather_yml_files(root) if root.exists() else []
    base = root if root.is_dir() else root.parent
    out = {}
    for f in files:
        try:
            st = f.stat()
            rel = str(f.relative_to(base)) if root.is_dir() else f.name
            out[rel] = (int(st.st_mtime_ns), int(st.st_size))
        except OSError:
            continue
    return out


def _logical_localization_id(path: Path, root: Path, lang: str) -> str:
    """Normalize english/japanese/simp_chinese variants to one logical file id."""
    base = root if root.is_dir() else root.parent
    try:
        rel = path.relative_to(base)
    except ValueError:
        rel = Path(path.name)
    parts = [x for x in rel.parts[:-1] if x.lower() not in KNOWN_SOURCE_LANGS]
    name = rel.name
    for known in KNOWN_SOURCE_LANGS:
        name = re.sub(rf'_l_{re.escape(known)}(?=\.yml$)', '_l_LANG', name, flags=re.I)
    if re.fullmatch(r'l_[a-z_]+\.yml', name, flags=re.I):
        name = 'l_LANG.yml'
    return '/'.join(parts + [name])

def _multilingual_source_view(root: Path, preferred_source: str = "english") -> dict:
    """Collect English, Simplified Chinese and Japanese entries in one global view."""
    root = Path(root)
    english: Dict[str, str] = {}
    chinese: Dict[str, str] = {}
    japanese: Dict[str, str] = {}
    paths = {"english": {}, "simp_chinese": {}, "japanese": {}}
    for f in gather_yml_files(root):
        try:
            lang, entries, _ = parse_localization_file(f)
        except Exception:
            continue
        if lang not in paths:
            continue
        bucket = {"english": english, "simp_chinese": chinese, "japanese": japanese}[lang]
        bucket.update(entries)
        for key in entries:
            paths[lang][key] = str(f)
    return {"english": english, "simp_chinese": chinese, "japanese": japanese, "paths": paths,
            "preferred_source": preferred_source}


def analyze_source_language_gaps(root: Path) -> dict:
    """Find translatable keys that exist in only one of English/Chinese sources.

    Dynamic/script-only values are ignored.  The comparison is only considered
    meaningful when both source languages are present under ``root``.
    """
    view = _multilingual_source_view(Path(root))
    english = view["english"]
    chinese = view["simp_chinese"]
    if not english or not chinese:
        return {
            "comparable": False, "has_gaps": False,
            "english_only": [], "chinese_only": [],
            "english_only_count": 0, "chinese_only_count": 0,
        }
    english_only = [k for k in sorted(set(english) - set(chinese))
                    if not looks_untranslatable(english.get(k, ""))]
    chinese_only = [k for k in sorted(set(chinese) - set(english))
                    if not looks_untranslatable(chinese.get(k, ""))]
    return {
        "comparable": True,
        "has_gaps": bool(english_only or chinese_only),
        "english_only": english_only,
        "chinese_only": chinese_only,
        "english_only_count": len(english_only),
        "chinese_only_count": len(chinese_only),
    }


def source_language_gap_reason_text(result: dict) -> str:
    parts = []
    en = int((result or {}).get("english_only_count", 0) or 0)
    zh = int((result or {}).get("chinese_only_count", 0) or 0)
    if en:
        parts.append(i18n.t('u9.source_english_only', count=en))
    if zh:
        parts.append(i18n.t('u9.source_chinese_only', count=zh))
    return " / ".join(parts) if parts else i18n.t('u9.source_no_gaps')


def gap_origin_counts(candidates: List[dict]) -> dict:
    """Count gaps by whether the localization key is shared or language-specific."""
    counts = {"english_only": 0, "chinese_only": 0, "shared": 0, "other": 0}
    for c in candidates or []:
        origin = c.get("source_origin", "")
        if origin in counts:
            counts[origin] += 1
        else:
            counts["other"] += 1
    counts["total"] = sum(counts.values())
    return counts


def gap_reason_text(candidates: List[dict], *, target_lang: str = "japanese") -> str:
    """Human-readable reason for a multilingual Japanese coverage failure."""
    counts = gap_origin_counts(candidates)
    parts = []
    if counts["english_only"]:
        parts.append(i18n.t('u9.gap_english_only.target', count=counts['english_only'], target_name=i18n.t("lang." + target_lang)))
    if counts["chinese_only"]:
        parts.append(i18n.t('u9.gap_chinese_only.target', count=counts['chinese_only'], target_name=i18n.t("lang." + target_lang)))
    if counts["shared"]:
        parts.append(i18n.t('u9.gap_shared', count=counts['shared']))
    if counts["other"]:
        parts.append(i18n.t('u9.gap_other', count=counts['other']))
    return " / ".join(parts) if parts else i18n.t('u9.gap_none')


def scan_translation_gaps(root: Path, preferred_source: str = "english", *, target_lang: str = "japanese") -> List[dict]:
    """Scan Japanese coverage against the union of English and Simplified Chinese.

    A localization key that exists in only one source language is not automatically a
    Japanese gap. Dynamic/script-only values are ignored. If the language-specific
    value contains translatable display text, however, the missing Japanese key is a
    real gap and is tagged with its source language so the UI can explain why.

    This makes the check symmetric: Chinese-basis translations are checked for
    English-only keys, and English-basis translations are checked for Chinese-only
    keys.
    """
    if target_lang != "japanese":
        data = _collect_mod_language_entries(Path(root), target_lang=target_lang)
        source, language_by_key = _relation_source_view(
            data["languages"], preferred_source, target_lang=target_lang)
        gaps = _external_gap_candidates(
            source, data["japanese"], data["english"], data["simp_chinese"],
            target_lang=target_lang, source_language_by_key=language_by_key)
        candidates = []
        for gap in gaps:
            key = gap["key"]
            language = gap["source_lang"]
            missing = gap["kind"] == "missing_key"
            candidates.append({
                "kind": i18n.t("u9.gap_missing_target" if missing else "u9.gap_foreign_target",
                               target_name=i18n.t("lang." + target_lang)),
                "logical_file": "", "source_file": data["language_paths"].get(language, {}).get(key, ""),
                "target_file": "" if missing else data["language_paths"].get(target_lang, {}).get(key, ""),
                "source_lang": language, "source_origin": gap["source_origin"], "key": key,
                "source": gap["source_text"], "target": gap["target_text"],
                "needs_llm": gap["needs_llm"], "confidence": gap["confidence"],
            })
        return candidates
    view = _multilingual_source_view(Path(root), preferred_source=preferred_source)
    english = view["english"]
    chinese = view["simp_chinese"]
    japanese = view["japanese"]
    paths = view["paths"]
    candidates: List[dict] = []

    for key in sorted(set(english) | set(chinese)):
        en = english.get(key)
        zh = chinese.get(key)
        if en is not None and zh is not None:
            origin = "shared"
        elif en is not None:
            origin = "english_only"
        else:
            origin = "chinese_only"

        # Prefer the requested basis when available, otherwise use the other language.
        if preferred_source == "simp_chinese" and zh is not None:
            source_lang, source = "simp_chinese", zh
        elif en is not None:
            source_lang, source = "english", en
        else:
            source_lang, source = "simp_chinese", zh or ""
        source_file = paths[source_lang].get(key, "")

        # If every available source value consists only of variables/script tokens,
        # omitting a Japanese copy does not affect displayed translatable text.
        available = [v for v in (en, zh) if v is not None]
        if available and all(looks_untranslatable(v) for v in available):
            continue

        if key not in japanese:
            kind = {
                "english_only": "英語固有キー欠損",
                "chinese_only": "中国語固有キー欠損",
                "shared": "日本語キーなし",
            }[origin]
            candidates.append({
                "kind": kind, "logical_file": "", "source_file": source_file,
                "target_file": "", "source_lang": source_lang, "source_origin": origin,
                "key": key, "source": source, "target": "", "needs_llm": False,
                "confidence": "確定",
            })
            continue

        target = japanese.get(key, "")
        target_file = paths["japanese"].get(key, "")
        if not target or looks_untranslatable(target):
            continue

        # Compare against both source-language variants. Matching a source verbatim
        # can be legitimate for Japanese/Chinese shared terminology, so reuse the
        # language-aware untranslated detector rather than raw equality alone.
        untranslated = False
        untranslated_source = source
        untranslated_lang = source_lang
        for lang, src in (("english", en), ("simp_chinese", zh)):
            if src is None:
                continue
            if looks_untranslated(src, target, lang):
                untranslated = True
                untranslated_source = src
                untranslated_lang = lang
                break
        foreign = looks_foreign_in_target(target, "japanese")
        if untranslated or foreign:
            ambiguous = foreign and not untranslated and len(PROTECT_RE.sub('', target).strip()) <= 80
            candidates.append({
                "kind": "英語/外国語残り", "logical_file": "",
                "source_file": paths[untranslated_lang].get(key, source_file),
                "target_file": target_file, "source_lang": untranslated_lang,
                "source_origin": origin, "key": key, "source": untranslated_source,
                "target": target, "needs_llm": ambiguous,
                "confidence": "要確認" if ambiguous else "高",
            })

    return candidates

def classify_monitor_candidates(provider: str, url: str, model: str, candidates: List[dict],
                                controller: Optional[TranslationController] = None,
                                api_key: str = "", batch_size: int = 40,
                                target_lang: str = DEFAULT_TARGET_LANG) -> Dict[int, bool]:
    """Use a small LLM only for ambiguous monitor candidates.

    Returns ``{candidate_index: True}`` for entries that should be translated to
    the target language. Definite missing-file/key candidates should not be passed here.
    """
    decisions: Dict[int, bool] = {}
    if not candidates:
        return decisions
    system = """あなたは日本語ゲームローカライズの軽量QA判定器です。
各行が『日本語版に残った未翻訳テキストで、日本語へ翻訳すべきか』だけを判定してください。
固有の商品名・人名・一般的な略語・コード・型番など、通常そのまま表示してよいものは NO。
英語などの説明文、UI語、文章、翻訳されるべき一般語は YES。
出力は入力と同じ番号を使い、必ず `N|||YES` または `N|||NO` の1行だけ。説明は禁止。"""
    if target_lang != DEFAULT_TARGET_LANG:
        target_name = target_language_name(target_lang)
        system = f"""You are a lightweight QA classifier for {target_name} game localization.
For each line, decide only whether it is untranslated text remaining in the {target_name} version and should be translated into {target_name}.
Use {target_name} localization conventions, not Japanese conventions.
Answer NO for proper product names, personal names, common abbreviations, code, and model numbers normally left unchanged in {target_name}.
Answer YES for foreign-language descriptions, UI terms, sentences, and ordinary words that should be localized into {target_name}.
Use the same input numbers and output exactly one `N|||YES` or `N|||NO` line per input. No explanations."""
    for start in range(0, len(candidates), max(1, batch_size)):
        if controller:
            controller.wait_if_paused()
        chunk = candidates[start:start + max(1, batch_size)]
        lines = []
        for i, c in enumerate(chunk):
            text = c.get("target") or c.get("source") or ""
            lines.append(f"{i}{BATCH_LINE_SEP}{text}")
        raw = call_llm_raw(provider, url, model, "\n".join(lines), system,
                           timeout=180, retries=2, controller=controller,
                           temperature=0.0, api_key=api_key)
        parsed = {}
        for line in raw.splitlines():
            if BATCH_LINE_SEP not in line:
                continue
            n, _, ans = line.partition(BATCH_LINE_SEP)
            n = n.strip()
            if n.isdigit():
                parsed[int(n)] = ans.strip().upper().startswith("YES")
        for i in range(len(chunk)):
            # Conservative fallback: keep the candidate if the model omitted it.
            decisions[start + i] = parsed.get(i, True)
    return decisions


def source_language_priority(source_lang: str, target_lang: str = DEFAULT_TARGET_LANG) -> int:
    """同じ出力先に複数の言語の原文があるとき、どれを原文にするかの順位（小さいほど優先）。

    english → simp_chinese → その他 → 翻訳先と同じ言語（修復：残った外国語だけを訳す）の順。
    翻訳先が english や simp_chinese のときは、その言語を原文から外して最後に回す。
    """
    if source_lang == target_lang:
        return 3
    if source_lang == "english":
        return 0
    if source_lang == "simp_chinese":
        return 1
    return 2


def remap_rel_dir(rel_dir: Path, target_lang: str) -> Path:
    """Map a source localization directory into an isolated target-language tree.

    If the source path already contains a known language directory, replace only
    that component (``english`` -> ``japanese`` etc.).  If no language directory
    exists -- including a YAML stored directly under ``localization`` -- prefix
    the relative path with the target language.  This guarantees generated
    Japanese YAML never shares the English/Chinese directory or the localization
    root directly.
    """
    raw_parts = [p for p in rel_dir.parts if p not in ("", ".")]
    has_language = any(p.lower() in KNOWN_SOURCE_LANGS for p in raw_parts)
    if has_language:
        parts = [target_lang if p.lower() in KNOWN_SOURCE_LANGS else p for p in raw_parts]
    else:
        parts = [target_lang, *raw_parts]
    return Path(*parts)


def rename_for_target(path: Path, target_lang: str, source_lang: str) -> str:
    marker = f"_l_{source_lang}"
    if marker in path.name:
        return path.name.replace(marker, f"_l_{target_lang}")
    if path.name.endswith(".yml"):
        return path.name[:-4] + f"_l_{target_lang}.yml"
    return path.name


def build_source_manifest(input_path: Path, exclude_lang_dir: Optional[str] = None) -> dict:
    """Build a stable source snapshot used for differential updates."""
    input_path = Path(input_path)
    files = gather_yml_files(input_path, exclude_lang_dir)
    base = input_path if input_path.is_dir() else input_path.parent
    manifest = {
        "schema": 1,
        "input": str(input_path.resolve()),
        "created_at": time.time(),
        "files": {},
    }
    for f in files:
        try:
            lines = localization_lines(read_localization_text(f))
            lang = detect_source_lang(f, lines)
            scan = scan_localization_lines(lines)
            entries = scan.entries()
        except Exception:
            continue
        rel = str(f.relative_to(base)) if input_path.is_dir() else f.name
        manifest["files"][rel] = {
            "language": lang,
            "keys": {k: text_hash(v) for k, v in entries.items()},
        }
        invalid_rows = scan.invalid_rows
        if invalid_rows:
            manifest["files"][rel]["invalid_rows"] = invalid_rows
    return manifest


def build_source_manifest_for_language(input_path: Path, language: str) -> dict:
    """Build a source manifest containing only one localization language."""
    manifest = build_source_manifest(input_path)
    manifest["files"] = {
        rel: row for rel, row in manifest.get("files", {}).items()
        if row.get("language") == language
    }
    manifest["language_filter"] = language
    return manifest


def compare_source_manifests(old: dict, new: dict) -> dict:
    """Return added/changed/removed keys and files between two manifests."""
    old_files = (old or {}).get("files", {})
    new_files = (new or {}).get("files", {})
    details = []
    counts = {"added": 0, "changed": 0, "removed": 0, "unchanged": 0,
              "added_files": 0, "removed_files": 0}
    for rel in sorted(set(old_files) | set(new_files)):
        if rel not in old_files:
            keys = new_files[rel].get("keys", {})
            counts["added_files"] += 1
            counts["added"] += len(keys)
            details.append({"file": rel, "kind": "added_file", "keys": sorted(keys)})
            continue
        if rel not in new_files:
            keys = old_files[rel].get("keys", {})
            counts["removed_files"] += 1
            counts["removed"] += len(keys)
            details.append({"file": rel, "kind": "removed_file", "keys": sorted(keys)})
            continue
        ok = old_files[rel].get("keys", {})
        nk = new_files[rel].get("keys", {})
        added = sorted(set(nk) - set(ok))
        removed = sorted(set(ok) - set(nk))
        changed = sorted(k for k in set(ok) & set(nk) if ok[k] != nk[k])
        unchanged = len(set(ok) & set(nk)) - len(changed)
        counts["added"] += len(added); counts["removed"] += len(removed)
        counts["changed"] += len(changed); counts["unchanged"] += unchanged
        if added or removed or changed:
            details.append({"file": rel, "kind": "modified",
                            "added": added, "changed": changed, "removed": removed})
    return {"counts": counts, "details": details}


def collect_missing_translation_keys(input_path: Path, output_path: Path, source_language: str,
                                     target_lang: str = DEFAULT_TARGET_LANG) -> dict:
    """Find translatable source keys that are currently absent from the target output.

    This is intentionally independent from the differential source manifest so a
    differential run can repair an incomplete Japanese output even when no prior
    snapshot exists. Only keys with actual translatable text are counted; dynamic
    references / token-only values continue to follow ``looks_untranslatable``.
    """
    input_path = Path(input_path)
    output_path = Path(output_path)
    files = gather_yml_files(input_path)
    base_dir = input_path if input_path.is_dir() else input_path.parent
    # Paradox loads localization keys across all Japanese YAML files in the
    # localization tree. Aggregate them so a key already supplied by a
    # supplemental/missing-key file is not falsely reported as absent.
    all_target_entries = {}
    if output_path.exists():
        target_files = gather_yml_files(output_path) if output_path.is_dir() else [output_path]
        for target_file in target_files:
            try:
                lang, entries, _ = parse_localization_file(target_file)
            except Exception:
                continue
            if lang == target_lang:
                all_target_entries.update(entries)
    details = []
    total = 0
    for source_file in files:
        try:
            lang, source_entries, _ = parse_localization_file(source_file)
        except Exception:
            continue
        if lang != source_language:
            continue
        rel_dir = source_file.parent.relative_to(base_dir) if input_path.is_dir() else Path('.')
        target_file = output_path / remap_rel_dir(rel_dir, target_lang) / rename_for_target(source_file, target_lang, source_language)
        missing = []
        for key, value in source_entries.items():
            if not value or looks_untranslatable(value):
                continue
            target_value = all_target_entries.get(key)
            if target_value is None or not str(target_value).strip():
                missing.append(key)
        if missing:
            total += len(missing)
            details.append({
                'source_file': str(source_file),
                'target_file': str(target_file),
                'keys': missing,
            })
    return {'count': total, 'details': details, 'source_language': source_language}


def save_source_manifest(cache_file: Path, manifest: dict):
    save_json(Path(cache_file).parent / SOURCE_MANIFEST_NAME, manifest)


def load_source_manifest(cache_file: Path) -> dict:
    return load_json(Path(cache_file).parent / SOURCE_MANIFEST_NAME, {})


def _save_partial_manifest(cache_file, current, completed):
    """更新済みのファイルだけ比較基準を進め、未処理分は前回のまま残す。"""
    previous = load_source_manifest(cache_file)
    files = {}
    if (isinstance(previous, dict) and isinstance(previous.get("files"), dict)
            and all(previous.get(k) == current.get(k)
                    for k in ("input", "target_lang", "language_filter"))):
        files.update(previous["files"])
    for rel in completed:
        if rel in current["files"]:
            files[rel] = current["files"][rel]
    save_source_manifest(cache_file, {**current, "files": files})


def build_chinese_reference_map(input_path: Path) -> Dict[str, str]:
    refs = {}
    for p in gather_yml_files(input_path):
        try:
            lang, entries, _ = parse_localization_file(p)
        except Exception:
            continue
        if lang == "simp_chinese":
            refs.update(entries)
    return refs


def _apply_batch_result(batch, translated_list, results, cache, source_lang, failed,
                        target_lang: str = DEFAULT_TARGET_LANG):
    if translated_list is None:
        for j in batch:
            results[j["line_idx"]] = j["value"]
            failed.add(j["line_idx"])
        return
    for j, protected_translation in zip(batch, translated_list):
        restored = restore_text(protected_translation, j["tokens"])
        if _requires_review(j["value"], restored):
            j["manual_review"] = True
        if not cache_entry_is_valid(j["value"], restored, source_lang, target_lang):
            results[j["line_idx"]] = j["value"]
            failed.add(j["line_idx"])
            cache.pop(j["hash"], None)
        else:
            results[j["line_idx"]] = restored
            cache[j["hash"]] = restored
            failed.discard(j["line_idx"])


def _source_issue(lines):
    """全物理行を調べる。コメント、言語見出し、値が空の正規の項目は破損ではない。"""
    scan = scan_localization_lines(lines)
    if scan.invalid_rows:
        return "u9.invalid_source_rows", scan.invalid_rows
    return (None if any(scan.rows) else "u9.empty_source"), []


def invalid_source_message(path, rows):
    return f"{path}:{', '.join(map(str, rows))} — {i18n.t('u9.invalid_source_rows')}"


def _source_problem(lines, path):
    key, rows = _source_issue(lines)
    if rows:
        return invalid_source_message(path, rows)
    return i18n.t(key) if key else None


def differential_row_counts(source, cache_file, target, *, chinese, provider, model, preset,
                            glossary_path, repair, extra_rules, cache=None, dictionary=None, sparse=None):
    """Count planned source rows and previous translations missed by this configuration.

    v6 cache keys keep the source hash separate from the translation settings.
    A changed settings hash need not be caused by the glossary alone.
    """
    if cache is None:
        cache = load_cache(cache_file)
    translated = {key.rsplit(":", 1)[-1] for key in cache if key.startswith("v6:")}
    terms, _ = dictionary if dictionary is not None else _translation_dictionary(glossary_path, target)
    mode = "chinese_basis" if chinese else "standard"
    total = repeated = 0
    planned = set()
    files = [sparse[1]] if sparse else gather_yml_files(Path(source), None if repair or chinese else target)
    for path in files:
        try:
            lines = localization_lines(sparse[2].lstrip("\ufeff") if sparse else read_localization_text(path))
            if _source_problem(lines, path):
                continue
            language = detect_source_lang(path, lines)
        except (OSError, UnicodeError):
            continue
        if chinese and language != "simp_chinese":
            continue
        repairing = language == target
        original = "english" if repairing else language
        # Within one file each row becomes a job. Later files reuse earlier results.
        queued = set()
        for line in lines:
            row = parse_line(line)
            if not row:
                continue
            value = row.group("value")
            if not value or looks_untranslatable(value) or (repairing and not foreign_in_output(value, target)):
                continue
            key = translation_cache_key(provider, model, preset, original, value, glossary=terms,
                                        translation_mode=mode, target_lang=target, extra_rules=extra_rules)
            if key in planned or (key in cache and cache_entry_is_valid(value, cache[key], original, target)):
                continue
            view = _source_view.get()
            if view is not None:
                view.jobs.add((path, row.group("key").strip(), key))
                view.qa_rows.add((path, row.group("key").strip()))
            total += 1
            repeated += key.rsplit(":", 1)[-1] in translated
            queued.add(key)
        planned.update(queued)
    return total, repeated


def process_file(in_path: Path, out_path: Path, url: str, model: str,
                 target_lang: str, cache: dict, workers: int, verbose: bool,
                 batch_size: int = 40, controller: Optional[TranslationController] = None,
                 glossary: Optional[dict] = None, preset: str = "General",
                 zh_refs: Optional[dict] = None, dual_source: bool = False,
                 cache_file: Optional[Path] = None, file_no: int = 0, file_total: int = 0,
                 provider: str = "Ollama", api_key: str = "", chinese_basis: bool = False,
                 normalize_spacing: bool = True, *, extra_rules: str = "", term_meta: Optional[dict] = None,
                 review_keys: Optional[set] = None, previous_keys=None):
    view = _source_view.get()
    snapshot = (hashlib.sha256(view.files[in_path]).hexdigest()
                if view is not None and in_path in view.files else _fingerprint(in_path))
    if review_keys is None:
        review_keys = set()
    if target_lang in {"english", "simp_chinese"}:
        dual_source = False  # 翻訳先そのものを原文・参考訳にしない
    raw = read_localization_text(in_path)
    lines = localization_lines(raw)
    rows = scan_localization_lines(lines).require_complete(in_path)
    if not any(rows):
        raise ValueError(i18n.t("u9.empty_source"))
    source_lang = detect_source_lang(in_path, lines)
    repair_target_file = source_lang == target_lang
    # 翻訳先と同じ言語のファイルは「修復」：残った外国語（英語）だけを訳す。日本語は v0.11.80 と同じ。
    translation_source_lang = "english" if repair_target_file else source_lang

    def key_zh_ref(key: str) -> str:
        """キャッシュのキーと LLM に渡す中国語の参考訳。探すとき・保存するとき・書き出すときで必ず同じ値にする。

        英中併用は英語の原文のときだけ使う（v0.12.0 まで、英語以外の原文では探すキーにだけ参考訳が入り、
        保存したキーと食い違ってキャッシュが当たらなかった）。
        """
        if translation_source_lang != "english":
            return ""
        return (zh_refs or {}).get(key, "")
    if repair_target_file and verbose:
        print(i18n.t('u9.repair_source_notice', target_lang=target_lang))

    def runtime_cfg():
        cfg = controller.get_runtime_settings() if controller else {}
        current_provider = cfg.get("provider", provider)
        current_model = cfg.get("model", model)
        current_url = cfg.get("url", url)
        current_preset = cfg.get("preset", preset)
        current_dual = target_lang not in {"english", "simp_chinese"} and bool(cfg.get("dual_source", dual_source))
        current_api_key = cfg.get("api_key", api_key)
        current_batch = max(1, int(cfg.get("batch_size", batch_size) or batch_size))
        current_workers = max(1, int(cfg.get("workers", workers) or workers))
        current_glossary, current_term_meta = _applied_glossary(cfg, target_lang, glossary, term_meta)
        # 既存の保存キーを変えず、今回の保留にだけ接続先と用語の照合条件を加える。
        endpoint = (current_url or default_url_for_provider(current_provider)).strip().rstrip("/")
        review_context = text_hash(json.dumps([endpoint, current_term_meta or {}], sort_keys=True))
        return {
            "provider": current_provider, "model": current_model, "url": current_url,
            "preset": current_preset, "dual_source": current_dual, "api_key": current_api_key,
            "batch_size": current_batch, "workers": current_workers, "glossary": current_glossary,
            "term_meta": current_term_meta, "review_context": review_context,
        }

    def job_hash(cfg, value, zh_ref):
        return translation_cache_key(
            cfg["provider"], cfg["model"], cfg["preset"], translation_source_lang, value,
            glossary=cfg["glossary"], dual_source=cfg["dual_source"], zh_ref=zh_ref if cfg["dual_source"] else "",
            translation_mode="chinese_basis" if chinese_basis else "standard",
            target_lang=target_lang, extra_rules=extra_rules)

    cfg = runtime_cfg()
    results = {}
    parsed_lines = []
    held = {}
    jobs = []
    for line, m in zip(lines, rows):
        if HEADER_PATTERN.match(line):
            parsed_lines.append(("header", re.sub(r'l_[a-z_]+', f'l_{target_lang}', line)))
            continue
        if not m:
            parsed_lines.append(("raw", line)); continue
        value = m.group("value")
        parsed_lines.append(("line", m))
        idx = len(parsed_lines) - 1
        if not value or looks_untranslatable(value):
            continue
        if repair_target_file and not foreign_in_output(value, target_lang):
            continue
        zh_ref = key_zh_ref(m.group("key").strip())
        h = job_hash(cfg, value, zh_ref)
        if h in cache and cache_entry_is_valid(value, cache[h], translation_source_lang, target_lang):
            results[idx] = cache[h]
            continue
        if h in cache and _requires_review(value, cache[h]):
            held[idx] = (m.group("key").strip(), value)
            continue
        view = _source_view.get()
        if view is not None and (in_path, m.group("key").strip(), h) not in view.jobs:
            raise ValueError(i18n.t("u1.diff_settings_changed"))
        if h in cache:
            cache.pop(h, None)
        protected, tokens = protect_text(value)
        jobs.append({
            "line_idx": idx, "key": m.group("key").strip(), "value": value,
            "protected": protected, "tokens": tokens, "hash": h,
            "zh_ref": zh_ref,
        })

    total_keys = sum(1 for k, _ in parsed_lines if k == "line")
    if verbose:
        print(i18n.t('u9.file_translation_summary_repair', source_lang=source_lang, total_keys=total_keys, translation_count=len(jobs)) if repair_target_file else i18n.t('u9.file_translation_summary', source_lang=source_lang, total_keys=total_keys, translation_count=len(jobs)))

    results.update({idx: value for idx, (_, value) in held.items()})
    failed = set(held)
    failure_reasons = {}
    deferred_systemic_failures = set()
    completed_jobs = 0
    cursor = 0

    # v0.7.6: バッチ境界ごとにGUI側の最新設定を読み直す。
    # モデル・URL・プロバイダ・バッチ・並列・プリセット等を翻訳途中でも安全に切り替えられる。
    while cursor < len(jobs):
        if controller:
            controller.wait_if_paused()
        cfg = runtime_cfg()
        group = []
        for _ in range(cfg["workers"]):
            if cursor >= len(jobs):
                break
            # 実行中の保留は送信直前の設定で判定し、保留行はバッチの枠を使わない。
            pending = []
            while cursor < len(jobs) and len(pending) < cfg["batch_size"]:
                j = jobs[cursor]
                cursor += 1
                j["hash"] = job_hash(cfg, j["value"], j["zh_ref"])
                if (j["hash"], cfg["review_context"]) in review_keys:
                    j["manual_review"] = True
                    failed.add(j["line_idx"])
                    results[j["line_idx"]] = j["value"]
                    completed_jobs += 1
                else:
                    pending.append(j)
            if pending:
                group.append(pending)
        if not group:
            continue

        def run_one(b):
            try:
                return b, translate_batch(cfg["url"], cfg["model"], b, translation_source_lang,
                                          cfg["glossary"], cfg["preset"], cfg["dual_source"],
                                          controller, cfg["provider"], cfg["api_key"], chinese_basis,
                                          target_lang=target_lang, extra_rules=extra_rules, term_meta=cfg["term_meta"]), None
            except StopRequested:
                return b, None, "__STOP__"
            except Exception as e:
                return b, None, redact_sensitive_text(str(e))

        if len(group) == 1:
            work_results = [run_one(group[0])]
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(group)) as ex:
                work_results = [f.result() for f in [ex.submit(run_one, b) for b in group]]

        for b, translated, err in work_results:
            if err == "__STOP__":
                raise StopRequested()
            _apply_batch_result(b, translated, results, cache, translation_source_lang, failed, target_lang)
            for job in b:
                if job.get("manual_review"):
                    review_keys.add((job["hash"], cfg["review_context"]))
                line_idx = job["line_idx"]
                if line_idx in failed:
                    failure_reasons[line_idx] = err or i18n.t('u9.unusable_llm_translation')
                else:
                    failure_reasons.pop(line_idx, None)
            completed_jobs += len(b)
            if err and verbose:
                print(i18n.t('u9.batch_failed', error=err))
            if cache_file:
                save_cache(cache_file, cache)
            if controller:
                controller.notify(kind="batch", file=str(in_path), file_no=file_no, file_total=file_total,
                                  done=completed_jobs, total=max(len(jobs), 1), key_count=len(b),
                                  active_model=cfg["model"], active_provider=provider_display_name(cfg["provider"]),
                                  active_batch=cfg["batch_size"], active_workers=cfg["workers"])
                controller.checkpoint({"current_file": str(in_path), "completed_in_file": completed_jobs,
                                       "total_in_file": len(jobs), "timestamp": time.time(),
                                       "runtime_settings": {k: cfg[k] for k in SAFE_CHECKPOINT_RUNTIME_KEYS if k in cfg}})
            if controller and controller.stop_event.is_set():
                raise StopRequested()

        # translate_batch only raises after the provider call exhausted its own
        # retries. Do not repeat that same systemic failure once per remaining key;
        # defer those jobs to the queue-level retry pass instead.
        transport_errors = [err for _b, _translated, err in work_results if err and err != "__STOP__"]
        if transport_errors:
            reason = transport_errors[0]
            for pending in jobs[cursor:]:
                failed.add(pending["line_idx"])
                deferred_systemic_failures.add(pending["line_idx"])
                failure_reasons[pending["line_idx"]] = i18n.t('u9.deferred_provider_failure', reason=reason)
            for batch, _translated, err in work_results:
                if err:
                    deferred_systemic_failures.update(j["line_idx"] for j in batch)
            if verbose and cursor < len(jobs):
                print(i18n.t('u9.provider_retry_deferred', count=len(jobs)-cursor))
            cursor = len(jobs)

    if failed:
        retry_jobs = [j for j in jobs if j["line_idx"] in failed and not j.get("manual_review")
                      and j["line_idx"] not in deferred_systemic_failures]
        if verbose:
            print(i18n.t('u9.single_retry_count', count=len(retry_jobs)))
        for j in retry_jobs:
            if controller:
                controller.wait_if_paused()
            cfg = runtime_cfg()
            j["hash"] = job_hash(cfg, j["value"], j["zh_ref"])
            if (j["hash"], cfg["review_context"]) in review_keys:
                j["manual_review"] = True
                continue
            try:
                tr = translate_batch(cfg["url"], cfg["model"], [j], translation_source_lang,
                                     cfg["glossary"], cfg["preset"], cfg["dual_source"],
                                     controller, cfg["provider"], cfg["api_key"], chinese_basis,
                                          target_lang=target_lang, extra_rules=extra_rules, term_meta=cfg["term_meta"])
                restored = restore_text(tr[0], j["tokens"])
                if _requires_review(j["value"], restored):
                    j["manual_review"] = True
                    review_keys.add((j["hash"], cfg["review_context"]))
                if not cache_entry_is_valid(j["value"], restored, translation_source_lang, target_lang):
                    cache.pop(j["hash"], None)
                    failure_reasons[j["line_idx"]] = i18n.t('u9.single_retry_unusable')
                else:
                    results[j["line_idx"]] = restored
                    cache[j["hash"]] = restored
                    failed.discard(j["line_idx"])
                    failure_reasons.pop(j["line_idx"], None)
            except StopRequested:
                raise
            except Exception as exc:
                failure_reasons[j["line_idx"]] = str(exc)
            if cache_file:
                save_cache(cache_file, cache)

    out_lines = []
    spaces_removed = 0
    for idx, (kind, data) in enumerate(parsed_lines):
        if kind == "header": out_lines.append(data); continue
        if kind == "raw": out_lines.append(data); continue
        m = data
        orig = m.group("value")
        translated = results.get(idx, orig)
        if normalize_spacing and (not repair_target_file or foreign_in_output(orig, target_lang)):
            translated, removed = normalize_cjk_spacing(translated, target_lang)
            spaces_removed += removed
        escaped_translated = escape_localization_value(translated)
        out_lines.append(f'{m.group("indent")}{m.group("key")}: {m.group("version") or ""}"{escaped_translated}"{m.group("trailing") or ""}')
    # 一部でも失敗した再実行では既存の訳文を残し、成功分はキャッシュから再開する。
    with translation_write():
        preserved = bool(failed) and out_path.exists()
        proposal = "\ufeff" + "\n".join(out_lines) + "\n"
        review_count = _stage_review(in_path, out_path, target_lang, rows, proposal,
                                     previous_keys or {}, bool(failed), snapshot)
        if not preserved and not review_count:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            _replace_translation(out_path, text=proposal, mod=_mod_label(in_path))
            if read_review(out_path).get("file_guard"):
                save_json(_review_path(out_path), {"version": 1, "state": "accepted"})
    failed_jobs = [
        {
            "key": j["key"],
            "reason": failure_reasons.get(j["line_idx"], i18n.t('u9.translation_failed')),
        }
        for j in jobs if j["line_idx"] in failed
    ]
    failed_jobs.extend({"key": key, "reason": i18n.t("u9.unusable_llm_translation")}
                       for key, _ in held.values())
    return {"jobs": len(jobs), "failed": len(failed), "keys": total_keys,
            "quote_reviews": review_count, "manual_review": bool(review_count or held) or any(j.get("manual_review") for j in jobs),
            "saved_jobs": len(jobs) - len(failed) + len(held),
            "failed_jobs": failed_jobs, "spaces_removed": 0 if preserved else spaces_removed,
            "preserved_existing": preserved}


def _destination_key(dest):
    return unicodedata.normalize("NFC", str(dest.resolve())).casefold()


def output_collision(pairs):
    """Resolve all destinations before writing any member, including unreadable inputs."""
    seen = {}
    for source, dest in pairs:
        path = dest.resolve()
        key = _destination_key(path)
        if key in seen:
            return f"{seen[key]} / {source} → {dest} — " + i18n.t("u7.guard.collision")
        seen[key] = source
    return ""


def _translation_plan(sources, base, output, target):
    return [(f, output / remap_rel_dir(f.parent.relative_to(base), target)
             / rename_for_target(f, target, lang)) for f, lang in sources]


def _preferred_sources(sources, base, output, target, invalid):
    """Use release order for languages. Hold collisions within the selected language."""
    groups = {}
    plan = _translation_plan(sources, base, output, target)
    for (path, lang), (_, dest) in zip(sources, plan):
        groups.setdefault(_destination_key(dest), []).append((lang, path, dest))
    destinations = {}
    for group in groups.values():
        selected = min(group, key=lambda row: (source_language_priority(row[0], target), str(row[1])))[0]
        winners = [(path, dest) for lang, path, dest in group if lang == selected]
        destinations.update(winners)
        if len(winners) > 1:
            message = f"{winners[0][1]} — " + i18n.t("u7.guard.held")
            invalid.update((path, message) for path, dest in winners)
    return destinations


def run_translation(input_path, output_path, model=DEFAULT_MODEL, url=DEFAULT_OLLAMA_URL,
                    target_lang=DEFAULT_TARGET_LANG, workers=1, batch_size=40,
                    cache_path=None, cache_dir=None, resume=True, verbose=True,
                    include_target_files=True, controller: Optional[TranslationController] = None,
                    glossary_path=None, preset="General", dual_source=False,
                    auto_qa=True, provider="Ollama", api_key="",
                    qa_backup_root=None, qa_repair_max_passes=2, normalize_spacing: bool = True, *, extra_rules: str = "",
                    review_keys: Optional[set] = None):
    input_path = Path(input_path)
    output_path = Path(output_path)
    output_path.mkdir(parents=True, exist_ok=True)
    target_lang = target_lang or DEFAULT_TARGET_LANG
    if target_lang in {"english", "simp_chinese"}:
        dual_source = False  # 英中併用（英語の原文＋中国語の参考訳）は、翻訳先が英語・中国語のときは使わない
    if cache_path:
        cache_file = Path(cache_path); cache_file.parent.mkdir(parents=True, exist_ok=True)
    elif cache_dir:
        cdir = Path(cache_dir); cdir.mkdir(parents=True, exist_ok=True); cache_file = cdir / CACHE_FILE_NAME
    else:
        cache_file = output_path / CACHE_FILE_NAME
    cache = load_cache(cache_file)
    completed_sources = set()
    previous_files = load_source_manifest(cache_file)
    previous_files = previous_files.get("files", {}) if isinstance(previous_files, dict) else {}
    quote_reviews = 0
    # 呼出元の同一キュー内だけで共有する。永続キャッシュには書き込まない。
    if review_keys is None:
        review_keys = set()
    current_manifest = build_source_manifest(input_path, None if include_target_files else target_lang)
    if target_lang != DEFAULT_TARGET_LANG:
        current_manifest["target_lang"] = target_lang
    confirmed = getattr(controller, "confirmed_dictionaries", None)
    glossary, term_meta = (confirmed[target_lang] if confirmed else
                           _translation_dictionary(glossary_path, target_lang, resolved=True))
    zh_refs = build_chinese_reference_map(input_path) if input_path.is_dir() else {}
    exclude = None if include_target_files else target_lang
    files = gather_yml_files(input_path, exclude)
    if not files:
        raise RuntimeError(i18n.t('u9.no_yaml_files'))

    file_errors = []
    invalid_files = {}
    encoding_recoveries = []
    llm_failures = []
    qa_report = []
    qa_repair_events = []
    qa_errors = qa_warnings = qa_notices = qa_repaired = 0
    qa_backup_dir = (create_qa_repair_backup_dir(Path(qa_backup_root), "normal_translation")
                     if auto_qa and qa_backup_root else None)

    # 処置は ID で判断する（文は画面の言語で変わるため。第3段 2-5 章）。文は表示とログ用。
    file_error_actions = {"skip_continue": i18n.t('u9.skip_continue'), "keep_result_continue": i18n.t('u9.keep_results_continue')}

    def collect_file_error(path: Path, stage: str, exc: Exception, action_id: str = "skip_continue"):
        action = file_error_actions[action_id]
        skipped = action_id == "skip_continue"
        safe_msg = redact_sensitive_obj(str(exc))
        row = {
            "file": str(path), "stage": stage, "error_type": type(exc).__name__,
            "message": safe_msg, "message_parts": [ui_status.message_part("u9.exception_detail", detail=safe_msg)], "action": action, "action_id": action_id, "skipped": skipped,
            "retryable": skipped and path not in invalid_files,
        }
        if path in invalid_files:
            row["source_error"] = invalid_files[path]
        file_errors.append(row)
        print(i18n.t('u9.file_error', stage=stage, action=action, path=path, error_type=type(exc).__name__, error=safe_msg))
        if controller:
            controller.notify(kind="file_error", **row)
        return safe_msg

    def save_error_report(interrupted: bool = False) -> Path:
        report_path = output_path / "translation_error_report.json"
        attempt = {
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "input": str(input_path), "output": str(output_path),
            "interrupted": bool(interrupted),
            "encoding_recoveries": encoding_recoveries,
            "file_errors": file_errors,
            "llm_failures": llm_failures,
            "summary": {
                "encoding_recoveries": len(encoding_recoveries),
                "skipped_files": sum(1 for row in file_errors if row.get("skipped")),
                "qa_errors": sum(1 for row in file_errors if not row.get("skipped")),
                "unresolved_llm_jobs": len(llm_failures),
            },
        }
        previous = load_json(report_path, {})
        attempts = list(previous.get("attempts") or []) if isinstance(previous, dict) else []
        attempts.append(attempt)
        payload = dict(attempt)
        payload["attempts"] = attempts
        payload["history_summary"] = {
            "attempts": len(attempts),
            "total_file_error_occurrences": sum(len(row.get("file_errors") or []) for row in attempts),
            "total_llm_failure_occurrences": sum(len(row.get("llm_failures") or []) for row in attempts),
            "recovered_on_latest_retry": len(attempts) > 1
                and not file_errors and not llm_failures
                and any((row.get("file_errors") or row.get("llm_failures")) for row in attempts[:-1]),
        }
        save_json(report_path, redact_sensitive_obj(payload))
        return report_path

    def sort_key(p):
        parts = [x.lower() for x in p.parts]; name = p.name.lower()
        is_en = "english" in parts or "_l_english" in name
        is_target = target_lang in parts or f"_l_{target_lang}" in name
        is_zh = "simp_chinese" in parts or "_l_simp_chinese" in name
        # Dual source時は中国語ファイル自体を別途出力しない（英語の参考として使用）
        return (0 if is_en else 3 if is_target else 2 if is_zh else 1, str(p))
    files = sorted(files, key=sort_key)
    # Preflight every file independently. One malformed file must not prevent the
    # remaining files (or later queue items) from being translated overnight.
    file_info = []
    for p in files:
        try:
            text, encoding = read_localization_text_with_encoding(p)
            lines = localization_lines(text)
            problem, rows = _source_issue(lines)
            if rows:
                # 同じ出力先に低優先度の言語や翻訳先の修復が書き込まないよう予約する。
                invalid_files[p] = invalid_source_message(p, rows)
            elif problem:
                raise ValueError(i18n.t(problem))
            source_lang = detect_source_lang(p, lines[:5])
            file_info.append((p, source_lang))
            if "+" in encoding:
                recovery = {
                    "file": str(p), "detected_encoding": encoding,
                    "action": i18n.t('u9.mixed_bom_repair'),
                }
                encoding_recoveries.append(recovery)
                print(i18n.t('u9.mixed_bom_detected', path=p, encoding=encoding))
                if controller:
                    controller.notify(kind="encoding_recovered", **recovery)
        except StopRequested:
            raise
        except Exception as exc:
            collect_file_error(p, "読み込み・文字コード判定", exc)
    if dual_source and any(lang == "english" for _p, lang in file_info):
        file_info = [(p, lang) for p, lang in file_info if lang != "simp_chinese"]

    file_info.sort(key=lambda row: (source_language_priority(row[1], target_lang), str(row[0])))

    print(i18n.t('u9.translation_settings', provider=provider, model=model, file_count=len(file_info), skipped_file_count=sum(1 for row in file_errors if row.get('skipped')), preset=preset, dual_source='ON' if dual_source else 'OFF'))
    base_dir = input_path if input_path.is_dir() else input_path.parent
    unreadable = [(Path(row["file"]), detect_source_lang(Path(row["file"]), []))
                  for row in file_errors if row["skipped"]]
    # An installed target file is the existing translation of its source, not
    # a second original. Keep target-only repair where there is no such source.
    installed = {_mod_target(f, target_lang, lang) for f, lang in file_info + unreadable if lang != target_lang}
    file_info = [(f, lang) for f, lang in file_info if lang != target_lang or f not in installed]
    destinations = _preferred_sources(file_info + unreadable, base_dir, output_path, target_lang, invalid_files)
    file_info = [(p, lang) for p, lang in file_info if p in destinations]
    processed = 0
    total_jobs = total_failed = spaces_removed = 0
    manual_review = False
    try:
        for i, (f, source_lang) in enumerate(file_info, 1):
            if controller:
                controller.wait_if_paused()
            try:
                out = destinations[f]
                if f in invalid_files:
                    manual_review = True
                    collect_file_error(f, "読み込み・文字コード判定", ValueError(invalid_files[f]))
                    continue
                print(f"[{i}/{len(file_info)}] {f.relative_to(base_dir) if input_path.is_dir() else f.name} -> {out}")
                stats = process_file(f, out, url, model, target_lang, cache, workers, verbose,
                                     batch_size, controller, glossary, preset, zh_refs, dual_source,
                                     cache_file, i, len(file_info), provider, api_key, False,
                                     normalize_spacing=normalize_spacing, extra_rules=extra_rules, term_meta=term_meta,
                                     review_keys=review_keys, previous_keys=previous_files.get(str(f.relative_to(base_dir)), {}).get("keys"))
            except StopRequested:
                raise
            except Exception as exc:
                safe_error = collect_file_error(f, "翻訳処理", exc)
                save_cache(cache_file, cache)
                if controller:
                    controller.checkpoint({"current_file": str(f), "file_error": safe_error,
                                           "timestamp": time.time()})
                continue
            quote_reviews += stats.get("quote_reviews", 0)
            if not stats["failed"] and not stats.get("quote_reviews"):
                completed_sources.add(str(f.relative_to(base_dir)))
            processed += 1; total_jobs += stats["jobs"]; total_failed += stats["failed"]
            spaces_removed += stats.get("spaces_removed", 0)
            manual_review = manual_review or stats.get("manual_review", False)
            for failed_job in stats.get("failed_jobs", []):
                llm_failures.append({"file": str(f), **failed_job})
            save_cache(cache_file, cache)
            if auto_qa and not stats.get("preserved_existing") and not stats.get("manual_review") and out.exists():
                try:
                    qa_terms, qa_meta = _qa_glossary(controller, target_lang, glossary, term_meta)
                    source_ref = f if source_lang != target_lang else None
                    if source_ref:
                        qa_result = qa_file_with_auto_repair(
                            out, source_ref, source_lang=source_lang, glossary=qa_terms,
                            model=model, url=url, provider=provider, api_key=api_key, preset=preset,
                            controller=controller,
                            chinese_basis=(source_lang == "simp_chinese" and target_lang in CHINESE_BASIS_TARGETS),
                            max_passes=qa_repair_max_passes, backup_dir=qa_backup_dir,
                            backup_relative_root=output_path, target_lang=target_lang,
                            normalize_spacing=normalize_spacing, extra_rules=extra_rules, term_meta=qa_meta)
                    else:
                        qa_result = qa_file_with_syntax_repair(out, source_ref, source_lang=source_lang, glossary=qa_terms,
                                                               target_lang=target_lang)
                        qa_result.update({"initial_errors":sum(x.get("severity")=="error" for x in qa_result["issues"]),
                                          "final_errors":sum(x.get("severity")=="error" for x in qa_result["issues"]),
                                          "repaired":qa_result.get("syntax_repaired",0), "repair_attempts":0,
                                          "backup":"", "rolled_back":False, "events":[]})
                    issues = qa_result["issues"]
                    spaces_removed += qa_result.get("spaces_removed", 0)
                    severe = sum(1 for x in issues if x["severity"] == "error")
                    warn = sum(1 for x in issues if x["severity"] == "warning")
                    notice = sum(1 for x in issues if x["severity"] == "notice")
                    repaired = int(qa_result.get("repaired", qa_result.get("syntax_repaired", 0)) or 0)
                    qa_errors += severe; qa_warnings += warn; qa_notices += notice; qa_repaired += repaired
                    qa_repair_events.extend({"source_file":str(f), "target_file":str(out), **event}
                                            for event in qa_result.get("events", []))
                    for issue in issues:
                        qa_report.append({"source_file":str(f), "target_file":str(out), **issue})
                    print(i18n.t('u9.qa_repair_summary', error_count=severe, warning_count=warn, notice_count=notice, repaired_count=repaired, repair_attempts=qa_result.get('repair_attempts',0)))
                except StopRequested:
                    raise
                except Exception as exc:
                    collect_file_error(out, "翻訳後QA", exc, action_id="keep_result_continue")
            if controller:
                if stats.get("preserved_existing"):
                    controller.notify(kind="file_preserved", message=i18n.t(
                        "u9.output_preserved", path=str(out), saved=stats["saved_jobs"],
                        failed=stats["failed"]))
                else:
                    controller.notify(kind="file_done", file=str(f), file_no=i, file_total=len(file_info))
                if controller.stop_event.is_set():
                    raise StopRequested()
    except StopRequested:
        save_cache(cache_file, cache)
        _save_partial_manifest(cache_file, current_manifest, completed_sources)
        report_path = save_error_report(interrupted=True)
        print(i18n.t('u9.saved_stop'))
        return {"processed": processed, "interrupted": True, "jobs": total_jobs, "failed": total_failed,
                "spaces_removed": spaces_removed,
                "skipped": sum(1 for row in file_errors if row.get("skipped")), "file_errors": file_errors,
                "warnings": sum(1 for row in file_errors if not row.get("skipped")),
                "encoding_recoveries": encoding_recoveries, "error_report": str(report_path),
                "cache": str(cache_file)}
    if not quote_reviews and not total_failed and not any(row.get("skipped") for row in file_errors):
        save_source_manifest(cache_file, current_manifest)
    else:
        _save_partial_manifest(cache_file, current_manifest, completed_sources)
    qa_report_path = output_path / "translation_qa_repair_report.json"
    if auto_qa:
        save_json(qa_report_path, {
            "schema":2, "generated_at":time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "mode":"normal_translation_auto_qa_repair", "backup_dir":str(qa_backup_dir or ""),
            "summary":{"errors":qa_errors, "warnings":qa_warnings, "notices":qa_notices, "repaired_keys":qa_repaired,
                       "repair_events":len(qa_repair_events)},
            "issues":qa_report, "repair_events":qa_repair_events,
        })
    report_path = save_error_report(interrupted=False)
    if quote_reviews:
        print(i18n.t("status.quote_review", count=quote_reviews))
    if file_errors or total_failed:
        print(i18n.t('u9.completed_with_warnings', skipped_file_count=sum(1 for row in file_errors if row.get('skipped')), failed_count=total_failed))
    elif not quote_reviews:
        print(i18n.t('u9.completed'))
    print(i18n.t('u9.spaces_removed', count=spaces_removed))
    return {"processed": processed, "quote_reviews": quote_reviews, "manual_review": manual_review, "interrupted": False, "jobs": total_jobs, "failed": total_failed,
            "spaces_removed": spaces_removed,
            "skipped": sum(1 for row in file_errors if row.get("skipped")), "file_errors": file_errors,
            "warnings": sum(1 for row in file_errors if not row.get("skipped")),
            "encoding_recoveries": encoding_recoveries, "error_report": str(report_path),
            "cache": str(cache_file), "manifest": str(cache_file.parent / SOURCE_MANIFEST_NAME),
            "qa_errors":qa_errors, "qa_warnings":qa_warnings, "qa_notices":qa_notices, "qa_repaired":qa_repaired,
            "qa_report":str(qa_report_path) if auto_qa else "", "qa_backup":str(qa_backup_dir or "")}


# ------------------------- QA / proofreading -------------------------

def typo_checks(text: str) -> List[dict]:
    issues = []
    rules = [
        (r'([、。！？])\1+', "句読点が重複しています"),
        (r'(です|ます|する|した)\1', "語句が重複している可能性があります"),
        (r'([ぁ-んァ-ヶ一-龯]{1,4})\1\1', "同じ語が連続している可能性があります"),
        (r'\s+[、。！？]', "句読点の直前に不要な空白があります"),
        (r'[、。！？]\s+[ぁ-んァ-ヶ一-龯]', "日本語文中に不要な半角空白があります"),
        (r'\?\?|！！|？？', "記号が重複しています"),
    ]
    for pattern, msg in rules:
        if re.search(pattern, text):
            issues.append({"severity": "warning", "type": "typo", "message": msg})
    pairs = [('（','）'), ('「','」'), ('『','』'), ('【','】')]
    for a,b in pairs:
        if text.count(a) != text.count(b):
            issues.append({"severity": "warning", "type": "typo", "message": f"括弧 {a}{b} の数が一致しません"})
    return issues


_PROPER_NOUN_KEY_RE = re.compile(
    r"(?:^dynn_|^dynnp_|^cn_|^nick_|^nickname_|^name_|(?:^|_)(?:character|dynasty|house|clan|given|first|last)_?name(?:_|$))",
    re.IGNORECASE,
)


def looks_like_proper_noun_candidate(key: str, source: str, target: str,
                                     source_lang: str = "english",
                                     source_path: Optional[Path] = None) -> Tuple[bool, str]:
    """Conservatively identify unchanged proper-name candidates.

    This is intentionally limited to unchanged Simplified-Chinese source text in
    name/dynasty files or keys. Ordinary sentences remain errors.
    """
    if source_lang != "simp_chinese" or (source or "").strip() != (target or "").strip():
        return False, ""
    plain = PROTECT_RE.sub("", source or "").strip()
    if not plain or len(plain) > 48 or re.search(r"[。！？!?；;：:]", plain):
        return False, ""
    path_text = str(source_path or "").replace("\\", "/").lower()
    if "/names/" in path_text or "/dynasties/" in path_text:
        return True, i18n.t('u9.proper_noun_path')
    if _PROPER_NOUN_KEY_RE.search(str(key or "")):
        return True, i18n.t('u9.proper_noun_key')
    return False, ""


def _qa_issue(key: str, severity: str, issue_type: str, message: str, value: str,
              *, rule_id: str, repairable: bool, recommended_action: str,
              reason: str = "", **details) -> dict:
    row = {
        "key": key, "severity": severity, "type": issue_type, "message": message,
        "value": value, "rule_id": rule_id, "repairable": bool(repairable),
        "recommended_action": recommended_action,
    }
    if reason:
        row["reason"] = reason
    row.update(details)
    return row


_QA_SCRIPT_PATTERNS = {
    "han": re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0002ee5f\U0002f800-\U0002fa1f\U00030000-\U000323af]'),
    "kana": re.compile(r'[\u3041-\u3096\u309d-\u309f\u30a1-\u30fa\u30fd-\u30ff\u31f0-\u31ff\uff66-\uff9f\U0001b000-\U0001b16f]'),
    "hangul": re.compile(r'[\u1100-\u11ff\u3130-\u318f\ua960-\ua97f\uac00-\ud7af\ud7b0-\ud7ff]'),
    "cyrillic": re.compile(r'[\u0400-\u052f\u1c80-\u1c8f\u2de0-\u2dff\ua640-\ua69f\U0001e030-\U0001e08f]'),
}
_QA_ENGLISH_FUNCTION_WORDS = frozenset({
    "the", "of", "and", "to", "in", "on", "for", "by", "with", "from", "is", "are",
    "this", "that", "your", "you", "will", "has", "have", "can", "be", "not",
})
_QA_ENGLISH_DISTINCTIVE_WORDS = frozenset({
    "the", "of", "and", "with", "this", "that", "your", "you", "will", "has", "have", "are",
})
_QA_ICON_TOKEN_RE = re.compile(r'@[A-Za-z_][A-Za-z0-9_]*!')
_QA_NAME_FILE_RE = re.compile(r'(?:^|_)(?:names|dynasties)(?:_l_[a-z_]+)?$', re.IGNORECASE)
_QA_NAME_PARTICLES = frozenset({'de', 'del', 'della', 'di', 'da', 'do', 'dos', 'du', 'des',
                               'van', 'von', 'der', 'den', 'la', 'le', 'of', 'al', 'el', 'bin', 'ibn'})
_QA_KOREAN_HAN_ANNOTATION_RE = re.compile(
    "(?<=" + _QA_SCRIPT_PATTERNS["hangul"].pattern + ")"
    + r'(?:\([\s' + _QA_SCRIPT_PATTERNS["han"].pattern[1:-1] + r']+\)|（[\s'
    + _QA_SCRIPT_PATTERNS["han"].pattern[1:-1] + r']+）)')


def _qa_visible_text(value: str) -> str:
    plain = _QA_ICON_TOKEN_RE.sub(' ', value or '')
    return PLACEHOLDER_RE.sub(' ', _SPACING_TOKEN_RE.sub(' ', PROTECT_RE.sub(' ', plain))).strip()


def script_mixture_issues(value: str, target_lang: str) -> List[Tuple[str, str, dict]]:
    """Return QA-only script contamination; Japanese behavior is deliberately unchanged."""
    if target_lang == DEFAULT_TARGET_LANG or target_lang not in TARGET_LANGUAGES:
        return []
    plain = _qa_visible_text(value)
    script = target_language_script(target_lang)
    issues = []
    for kind, pattern in _QA_SCRIPT_PATTERNS.items():
        if kind == script:
            continue
        characters = pattern.findall(plain)
        if not characters:
            continue
        annotation_characters = []
        if target_lang == "korean" and kind == "han":
            annotations = _QA_KOREAN_HAN_ANNOTATION_RE.findall(plain)
            annotation_characters = pattern.findall(''.join(annotations))
        outside_count = len(characters) - len(annotation_characters)
        if outside_count:
            severity = "notice" if kind == "cyrillic" and script != "latin" else "warning"
            issues.append((kind, severity, {"count": outside_count}))
        if annotation_characters:
            issues.append((kind, "notice", {"count": len(annotation_characters)}))
    return issues


def english_left_in_target(value: str, target_lang: str) -> bool:
    """Conservative QA notice, independent of translation/retry validation."""
    if target_lang in {DEFAULT_TARGET_LANG, "english"} or target_lang not in TARGET_LANGUAGES:
        return False
    plain = _qa_visible_text(value)
    words = re.findall(r"[^\W_]+(?:['’][^\W_]+)?", plain)
    words = [word for word in words if not any(character.isdigit() for character in word)
             and not word.isupper()]
    if target_language_script(target_lang) == "latin":
        if len(words) < 3:
            return False
        lower_words = [word.lower() for word in words]
        function_count = sum(word in _QA_ENGLISH_FUNCTION_WORDS for word in lower_words)
        distinctive_count = sum(word in _QA_ENGLISH_DISTINCTIVE_WORDS for word in lower_words)
        return distinctive_count >= 2 and function_count / len(words) >= 0.4
    english_words = re.findall(r"[A-Za-z0-9_]+(?:['’][A-Za-z0-9_]+)?", plain)
    english_words = [word for word in english_words if not word.isupper()
                     and not re.search(r'[0-9_]', word)]
    return sum(len(word) for word in english_words) >= 4 and (
        len(english_words) >= 2 or any(len(word) >= 4 for word in english_words))


def _qa_same_as_source_candidate(key: str, source: str, target: str, source_lang: str,
                                 target_lang: str, source_path: Optional[Path]) -> bool:
    if (target_lang == DEFAULT_TARGET_LANG or target_lang not in TARGET_LANGUAGES or source_lang == target_lang
            or source.strip() != target.strip()):
        return False
    plain = _qa_visible_text(source)
    if len(plain) <= 3 or not any(character.isalpha() for character in plain):
        return False
    words = re.findall(r"[^\W\d_]+(?:['’][^\W\d_]+)?", plain)
    if not words or all(word.isupper() for word in words):
        return False
    name_words = [re.sub(r"^[dl]['’]", '', word, flags=re.IGNORECASE) for word in words]
    if any(word[0].isupper() for word in name_words) and all(
            word[0].isupper() or word.lower() in _QA_NAME_PARTICLES for word in name_words):
        return False
    if re.fullmatch(r'[A-Za-z0-9_.+\-/]+', plain) and any(character.isdigit() for character in plain):
        return False
    path_text = str(source_path or '').replace('\\', '/').lower()
    if (_PROPER_NOUN_KEY_RE.search(key) or '/names/' in path_text or '/dynasties/' in path_text
            or _QA_NAME_FILE_RE.search(Path(path_text).stem)):
        return False
    return True


def qa_entries(target_entries: Dict[str,str], source_entries: Optional[Dict[str,str]] = None,
               source_lang: str = "english", glossary: Optional[dict] = None,
               source_path: Optional[Path] = None, target_lang: str = DEFAULT_TARGET_LANG,
               term_meta: Optional[dict] = None) -> List[dict]:
    """QA Japanese localization against an optional source localization.

    ``source_lang`` may be ``english`` or ``simp_chinese``.  Chinese-source QA is
    deliberately conservative: it flags an exact unchanged Chinese source string,
    missing keys, protected-token mismatches and glossary terminology mismatches.
    It does not treat all Han characters as untranslated because normal Japanese
    localization also contains kanji.
    """
    issues = []
    glossary = glossary or {}
    for key, value in target_entries.items():
        for kind, severity, detail in script_mixture_issues(value, target_lang):
            message_key = 'u9.script_' + kind + '_in_target'
            issues.append(_qa_issue(key, severity, "script_" + kind, i18n.t(message_key, **detail), value,
                                    rule_id="QA-SCRIPT-" + kind.upper() + "-001", repairable=False,
                                    recommended_action=i18n.t('u9.review_content'),
                                    message_parts=[ui_status.message_part(message_key, **detail)], **detail))
        if english_left_in_target(value, target_lang):
            issues.append(_qa_issue(key, "notice", "english_left", i18n.t('u9.english_left_in_target'), value,
                                    rule_id="QA-ENGLISH-LEFT-001", repairable=False,
                                    recommended_action=i18n.t('u9.review_content'),
                                    message_parts=[ui_status.message_part('u9.english_left_in_target')]))
        _, removable_spaces = normalize_cjk_spacing(value, target_lang)
        if removable_spaces:
            issues.append(_qa_issue(key, "notice", "cjk_space",
                                    i18n.t('u9.extra_spaces', count=removable_spaces), value,
                                    rule_id="QA-SPACE-001", repairable=False,
                                    recommended_action=i18n.t('u9.review_content'), message_parts=[ui_status.message_part('u9.extra_spaces', count=removable_spaces)]))
        # English residues can be detected without a source file.  When a source
        # entry is present, looks_untranslated() below performs the source-aware
        # check so the same issue is not reported twice.
        if (not source_entries or key not in source_entries) and foreign_in_output(value, target_lang):
            label = (i18n.t('u9.untranslated_chinese_candidate') if target_lang == DEFAULT_TARGET_LANG and looks_like_chinese_in_japanese(value)
                     else i18n.t('u9.untranslated_english_candidate'))
            issues.append(_qa_issue(key, "error", "untranslated", label, value,
                                    rule_id="QA-UNTRANSLATED-EN-001", repairable=False,
                                    recommended_action=i18n.t('u9.specify_source_retranslate'), message_parts=[ui_status.message_part('u9.untranslated_chinese_candidate') if target_lang == DEFAULT_TARGET_LANG and looks_like_chinese_in_japanese(value) else ui_status.message_part('u9.untranslated_english_candidate')]))
        for item in (typo_checks(value) if target_lang == DEFAULT_TARGET_LANG else ()):
            issues.append({"key": key, "value": value, "rule_id":"QA-TYPO-001",
                           "repairable":False, "recommended_action":i18n.t('u9.review_content_reason'), **item})
        if _unexpected_marker((source_entries or {}).get(key, ""), value):
            issues.append(_qa_issue(key, "error", "placeholder", i18n.t('u9.internal_placeholder'), value,
                                    rule_id="QA-PLACEHOLDER-001", repairable=bool(source_entries and key in source_entries),
                                    recommended_action=i18n.t('u9.retranslate_source'), message_parts=[ui_status.message_part('u9.internal_placeholder')]))
        if source_entries and key in source_entries:
            src = source_entries[key]
            if unusable_translation(src, value, source_lang, target_lang):
                proper, reason = (looks_like_proper_noun_candidate(key, src, value, source_lang, source_path)
                                  if target_lang == DEFAULT_TARGET_LANG else (False, ""))
                if proper:
                    issues.append(_qa_issue(key, "notice", "proper_noun_untranslated",
                                            i18n.t('u9.proper_noun_notice'), value,
                                            rule_id="QA-PROPER-NOUN-001", repairable=False,
                                            recommended_action=i18n.t('u9.review_proper_noun'), reason=reason, message_parts=[ui_status.message_part('u9.proper_noun_notice')]))
                else:
                    msg = i18n.t('u9.untranslated_chinese_source') if source_lang == "simp_chinese" else i18n.t('u9.untranslated_source')
                    issues.append(_qa_issue(key, "error", "untranslated", msg, value,
                                            rule_id="QA-UNTRANSLATED-ZH-001" if source_lang == "simp_chinese" else "QA-UNTRANSLATED-EN-002",
                                            repairable=True, recommended_action=i18n.t('u9.retranslate_unchanged'), message_parts=[ui_status.message_part('u9.untranslated_chinese_source') if source_lang == "simp_chinese" else ui_status.message_part('u9.untranslated_source')]))
            elif _qa_same_as_source_candidate(key, src, value, source_lang, target_lang, source_path):
                issues.append(_qa_issue(key, "warning", "same_as_source",
                                        i18n.t('u9.identical_source'), value,
                                        rule_id="QA-SAME-AS-SOURCE-001", repairable=False,
                                        recommended_action=i18n.t('u9.review_identical_source'), message_parts=[ui_status.message_part('u9.identical_source')]))
            src_tokens = extract_protected_tokens(src)
            dst_tokens = extract_protected_tokens(value)
            if not _tokens_match(src_tokens, dst_tokens):
                issues.append(_qa_issue(key, "error", "syntax", i18n.t('u9.token_mismatch'), value,
                                        rule_id="QA-TOKEN-001", repairable=True,
                                        recommended_action=i18n.t('u9.repair_tokens_action'),
                                        expected_tokens=src_tokens, actual_tokens=dst_tokens, message_parts=[ui_status.message_part('u9.token_mismatch')]))
            # Translation-term QA: if a registered source term is present, require
            # its fixed Japanese term in the target.  This is especially useful for
            # Chinese historical/institutional terminology.
            for src_term in match_glossary_terms(glossary, src, fold_case=False, term_meta=term_meta):
                dst_term = glossary[src_term]
                if dst_term and dst_term not in value:
                    issues.append({
                        "key": key, "severity": "warning", "type": "term_mismatch",
                        "message": i18n.t('u9.glossary_not_applied', source_term=src_term, target_term=dst_term), "message_parts": [ui_status.message_part('u9.glossary_not_applied', source_term=src_term, target_term=dst_term)],
                        "value": value, "source_term": src_term, "expected_term": dst_term,
                        "rule_id":"QA-TERM-001", "repairable":False,
                        "recommended_action":i18n.t('u9.review_glossary'),
                    })
    if source_entries:
        missing = set(source_entries) - set(target_entries)
        extra = set(target_entries) - set(source_entries)
        for key in sorted(missing):
            issues.append(_qa_issue(key, "error", "missing_key", i18n.t('u9.missing_target_key'), "",
                                    rule_id="QA-MISSING-KEY-001", repairable=True,
                                    recommended_action=i18n.t('u9.translate_add_key'), message_parts=[ui_status.message_part('u9.missing_target_key')]))
        for key in sorted(extra):
            issues.append(_qa_issue(key, "warning", "extra_key", i18n.t('u9.extra_target_key'), target_entries[key],
                                    rule_id="QA-EXTRA-KEY-001", repairable=False,
                                    recommended_action=i18n.t('u9.review_extra_key'), message_parts=[ui_status.message_part('u9.extra_target_key')]))
    return issues


def qa_file(target_path: Path, source_path: Optional[Path] = None, source_lang: Optional[str] = None,
            glossary: Optional[dict] = None, target_lang: str = DEFAULT_TARGET_LANG,
            term_meta: Optional[dict] = None) -> List[dict]:
    _, target_entries, _ = parse_localization_file(Path(target_path))
    source_entries = None
    detected_lang = source_lang or "english"
    if source_path and Path(source_path).exists():
        detected_lang, source_entries, _ = parse_localization_file(Path(source_path))
        if source_lang:
            detected_lang = source_lang
    issues = qa_entries(target_entries, source_entries, detected_lang, glossary, source_path=source_path,
                        target_lang=target_lang, term_meta=term_meta)
    def line_map(lines):
        result = {}
        for number, line in enumerate(lines, 1):
            match = parse_line(line)
            if match:
                result[match.group("key").strip()] = number
        return result
    _, _, target_lines = parse_localization_file(Path(target_path))
    target_line_map = line_map(target_lines)
    source_line_map = {}
    if source_path and Path(source_path).exists():
        _, _, source_lines = parse_localization_file(Path(source_path))
        source_line_map = line_map(source_lines)
    for issue in issues:
        key = issue.get("key")
        issue["source_line"] = source_line_map.get(key)
        issue["target_line"] = target_line_map.get(key)
    return issues


def _edge_token_counts(source: str) -> Tuple[int, int]:
    """Return how many protected tokens are safely anchored at source edges."""
    matches = list(PROTECT_RE.finditer(source or ""))
    if not matches:
        return 0, 0
    protected = [False] * len(source)
    for m in matches:
        for i in range(m.start(), m.end()):
            protected[i] = True
    plain_positions = [i for i, ch in enumerate(source) if not protected[i] and not ch.isspace()]
    if not plain_positions:
        return len(matches), 0
    first_plain, last_plain = plain_positions[0], plain_positions[-1]
    prefix = sum(1 for m in matches if m.end() <= first_plain)
    suffix = sum(1 for m in matches if m.start() > last_plain)
    return prefix, suffix


def repair_syntax_tokens(source: str, target: str) -> Tuple[str, bool]:
    """Restore only protected tokens whose insertion point is mechanically safe.

    A repair is allowed only when the target token sequence equals the source token
    sequence after removing some source-edge tokens.  Internal-token mismatches,
    reordered tokens and target-only tokens are deliberately left untouched.
    """
    src_tokens = extract_protected_tokens(source)
    dst_tokens = extract_protected_tokens(target)
    if src_tokens == dst_tokens:
        return target, False
    prefix_cap, suffix_cap = _edge_token_counts(source)
    candidates = []
    n = len(src_tokens)
    for prefix_missing in range(prefix_cap + 1):
        for suffix_missing in range(suffix_cap + 1):
            if prefix_missing + suffix_missing == 0 or prefix_missing + suffix_missing > n:
                continue
            end = n - suffix_missing if suffix_missing else n
            if src_tokens[prefix_missing:end] == dst_tokens:
                candidates.append((prefix_missing, suffix_missing))
    # More than one valid placement means duplicates made the position ambiguous.
    if len(candidates) != 1:
        return target, False
    prefix_missing, suffix_missing = candidates[0]
    prefix = ''.join(src_tokens[:prefix_missing])
    suffix = ''.join(src_tokens[len(src_tokens) - suffix_missing:]) if suffix_missing else ''
    return prefix + target + suffix, True


def qa_file_with_syntax_repair(target_path: Path, source_path: Optional[Path] = None,
                               source_lang: Optional[str] = None, glossary: Optional[dict] = None,
                               target_lang: str = DEFAULT_TARGET_LANG) -> dict:
    """Run QA, safely repair missing edge tokens, persist, then QA again."""
    target_path = Path(target_path)
    require_no_review(target_path)
    initial = qa_file(target_path, source_path, source_lang=source_lang, glossary=glossary, target_lang=target_lang)
    syntax_initial = [x for x in initial if x.get("type") == "syntax"]
    repaired = 0
    if syntax_initial and source_path and Path(source_path).exists():
        _, source_entries, _ = parse_localization_file(Path(source_path))
        _, target_entries, _ = parse_localization_file(target_path)
        updates = {}
        for issue in syntax_initial:
            key = issue.get("key")
            if key not in source_entries or key not in target_entries:
                continue
            new_value, changed = repair_syntax_tokens(source_entries[key], target_entries[key])
            if changed:
                updates[key] = new_value
        if updates:
            repaired = upsert_localization_values(target_path, updates, target_lang)
    final = qa_file(target_path, source_path, source_lang=source_lang, glossary=glossary, target_lang=target_lang)
    syntax_unresolved = sum(1 for x in final if x.get("type") == "syntax")
    return {
        "issues": final,
        "syntax_detected": len(syntax_initial),
        "syntax_repaired": repaired,
        "syntax_unresolved": syntax_unresolved,
    }


def create_qa_repair_backup_dir(backup_root: Path, label: str = "qa_auto_repair") -> Path:
    safe_label = re.sub(r"[^0-9A-Za-z_.\-\u3040-\u30ff\u4e00-\u9fff]+", "_", label).strip("_") or "qa_auto_repair"
    root = Path(backup_root) / f"{time.strftime('%Y%m%d_%H%M%S')}_{safe_label}"
    suffix = 1
    candidate = root
    while candidate.exists():
        candidate = root.with_name(f"{root.name}_{suffix}")
        suffix += 1
    candidate.mkdir(parents=True, exist_ok=False)
    save_json(candidate / "manifest.json", {
        "schema": 1, "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "kind": "qa_auto_repair", "files": [],
    })
    return candidate


def _backup_qa_repair_target(target_path: Path, backup_dir: Path,
                             relative_root: Optional[Path] = None) -> Path:
    target_path = Path(target_path)
    backup_dir = Path(backup_dir)
    try:
        if not relative_root:
            raise ValueError("relative root unavailable")
        relative = target_path.relative_to(Path(relative_root))
    except ValueError:
        relative = Path(hashlib.sha1(str(target_path.parent).encode()).hexdigest()[:10]) / target_path.name
    destination = backup_dir / "files" / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.exists() and target_path.exists():
        shutil.copy2(target_path, destination)
        manifest_path = backup_dir / "manifest.json"
        manifest = load_json(manifest_path, {})
        files = list(manifest.get("files") or [])
        files.append({"original": str(target_path), "backup": str(destination)})
        manifest["files"] = files
        save_json(manifest_path, manifest)
    return destination


def qa_file_with_auto_repair(target_path: Path, source_path: Path, *,
                             source_lang: Optional[str] = None, glossary: Optional[dict] = None,
                             model: str = DEFAULT_MODEL, url: str = DEFAULT_OLLAMA_URL,
                             provider: str = "Ollama", api_key: str = "", preset: str = "General",
                             controller: Optional[TranslationController] = None,
                             chinese_basis: bool = False, max_passes: int = 2,
                             backup_dir: Optional[Path] = None,
                             backup_relative_root: Optional[Path] = None,
                             progress_context: Optional[dict] = None,
                             target_lang: str = DEFAULT_TARGET_LANG,
                             normalize_spacing: bool = True, extra_rules: str = "", term_meta: Optional[dict] = None) -> dict:
    """Back up a translated file, repair QA errors, and re-run QA.

    Warnings and notices are deliberately never changed. Safe edge-token repair is attempted
    before LLM retranslation. A file is rolled back if repair does not reduce errors.
    """
    target_path, source_path = Path(target_path), Path(source_path)
    progress_context = dict(progress_context or {})
    def notify(stage: str, **details):
        if controller and progress_context:
            controller.notify(kind="qa_repair_progress",stage=stage,
                              source_file=str(source_path),target_file=str(target_path),
                              **progress_context,**details)
    notify("initial_qa")
    detected_lang, source_entries, source_lines = parse_localization_file(source_path)
    if problem := _source_problem(source_lines, source_path):
        raise ValueError(problem)
    detected_lang = source_lang or detected_lang
    require_no_review(target_path)
    glossary, term_meta = _qa_glossary(controller, target_lang, glossary, term_meta)
    initial = qa_file(target_path, source_path, source_lang=detected_lang, glossary=glossary, target_lang=target_lang, term_meta=term_meta)
    initial_errors = [x for x in initial if x.get("severity") == "error"]
    events = []
    backup_path = None
    if not initial_errors:
        return {"issues": initial, "initial_errors": 0, "final_errors": 0, "repaired": 0,
                "repair_attempts": 0, "backup": "", "rolled_back": False, "events": events,
                "spaces_removed": 0}
    if backup_dir:
        notify("backup",initial_errors=len(initial_errors))
        backup_path = _backup_qa_repair_target(target_path, Path(backup_dir), backup_relative_root)

    repaired_keys = set()
    manual_review_keys = set()
    spaces_removed = 0
    attempts = 0
    for pass_no in range(1, max(1, int(max_passes)) + 1):
        if controller:
            controller.wait_if_paused()
        glossary, term_meta = _qa_glossary(controller, target_lang, glossary, term_meta)
        current = qa_file(target_path, source_path, source_lang=detected_lang, glossary=glossary, target_lang=target_lang, term_meta=term_meta)
        errors = [x for x in current if x.get("severity") == "error" and x.get("repairable")]
        if not errors:
            break
        notify("repair_pass",pass_no=pass_no,repairable_errors=len(errors))
        attempts = pass_no
        _, target_entries, _ = parse_localization_file(target_path)
        updates = {}

        # First use deterministic repair where token position is unambiguous.
        for issue in errors:
            if issue.get("type") != "syntax":
                continue
            key = issue.get("key")
            if key in source_entries and key in target_entries:
                value, changed = repair_syntax_tokens(source_entries[key], target_entries[key])
                if changed:
                    updates[key] = value
                    events.append({"pass": pass_no, "key": key, "issue_type": "syntax",
                                   "action": "safe_token_repair", "result": "updated"})
        if updates:
            notify("mechanical_repair",pass_no=pass_no,repair_keys=len(updates))
            upsert_localization_values(target_path, updates, target_lang)
            repaired_keys.update(updates)

        glossary, term_meta = _qa_glossary(controller, target_lang, glossary, term_meta)
        current = qa_file(target_path, source_path, source_lang=detected_lang, glossary=glossary, target_lang=target_lang, term_meta=term_meta)
        retry_by_key = {}
        for issue in current:
            if issue.get("severity") != "error" or not issue.get("repairable"):
                continue
            key = issue.get("key")
            view = _source_view.get()
            if view is not None and (source_path, key) not in view.qa_rows:
                continue
            if key in manual_review_keys:
                continue
            if key in source_entries and issue.get("type") in {"missing_key", "untranslated", "placeholder", "syntax"}:
                retry_by_key[key] = issue.get("type")
        if not retry_by_key:
            continue

        notify("llm_retranslate",pass_no=pass_no,repair_keys=len(retry_by_key))

        jobs = []
        for key, issue_type in retry_by_key.items():
            source_value = source_entries[key]
            protected, tokens = protect_text(source_value)
            jobs.append({"key": key, "value": source_value, "protected": protected,
                         "tokens": tokens, "issue_type": issue_type})
        try:
            glossary, term_meta = _qa_glossary(controller, target_lang, glossary, term_meta)
            translated = translate_batch(url, model, jobs, detected_lang, glossary=glossary,
                                         preset=preset, controller=controller, provider=provider,
                                         api_key=api_key, chinese_basis=chinese_basis,
                                         target_lang=target_lang, extra_rules=extra_rules, term_meta=term_meta)
        except StopRequested:
            raise
        except Exception as exc:
            for job in jobs:
                events.append({"pass": pass_no, "key": job["key"], "issue_type": job["issue_type"],
                               "action": "retranslate", "result": "failed",
                               "error_type": type(exc).__name__, "message": str(exc),
                               "message_parts": [ui_status.message_part("u9.exception_detail", detail=str(exc))]})
            break
        updates = {}
        for job, translated_value in zip(jobs, translated):
            restored = restore_text(translated_value, job["tokens"])
            valid = cache_entry_is_valid(job["value"], restored, detected_lang, target_lang)
            if not valid and _requires_review(job["value"], restored):
                manual_review_keys.add(job["key"])
            if valid:
                if normalize_spacing:
                    restored, removed = normalize_cjk_spacing(restored, target_lang)
                    spaces_removed += removed
                updates[job["key"]] = restored
                repaired_keys.add(job["key"])
            events.append({"pass": pass_no, "key": job["key"], "issue_type": job["issue_type"],
                           "action": "retranslate", "result": "updated" if valid else "rejected_by_validation"})
        if updates:
            upsert_localization_values(target_path, updates, target_lang)

        notify("recheck",pass_no=pass_no,updated_keys=len(updates))

    notify("final_qa")
    glossary, term_meta = _qa_glossary(controller, target_lang, glossary, term_meta)
    final = qa_file(target_path, source_path, source_lang=detected_lang, glossary=glossary, target_lang=target_lang, term_meta=term_meta)
    final_errors = [x for x in final if x.get("severity") == "error"]
    rolled_back = False
    if repaired_keys and len(final_errors) >= len(initial_errors) and backup_path and backup_path.exists():
        notify("rollback",final_errors=len(final_errors),initial_errors=len(initial_errors))
        _replace_translation(target_path, backup=backup_path)
        rolled_back = True
        events.append({"pass": attempts, "key": "", "issue_type": "file",
                       "action": "rollback", "result": "restored",
                       "reason": i18n.t('u9.repair_no_improvement')})
        glossary, term_meta = _qa_glossary(controller, target_lang, glossary, term_meta)
        final = qa_file(target_path, source_path, source_lang=detected_lang, glossary=glossary, target_lang=target_lang, term_meta=term_meta)
        final_errors = [x for x in final if x.get("severity") == "error"]
    return {
        "issues": final, "initial_errors": len(initial_errors), "final_errors": len(final_errors),
        "repaired": len(repaired_keys), "repair_attempts": attempts,
        "backup": str(backup_path or ""), "rolled_back": rolled_back, "events": events,
        "spaces_removed": 0 if rolled_back else spaces_removed,
    }


def collect_translation_qa_pairs(input_path: Path, output_path: Path,
                                 source_langs: Iterable[str] = ("english", "simp_chinese"),
                                 target_lang: str = DEFAULT_TARGET_LANG) -> List[dict]:
    """Map source localization files to the Japanese outputs used by translation jobs."""
    input_path, output_path = Path(input_path), Path(output_path)
    # source_langs=None は「翻訳先以外のすべての言語」。
    allowed = (set(source_langs) if source_langs is not None else set(KNOWN_SOURCE_LANGS)) - {target_lang}
    files = gather_yml_files(input_path)
    base_dir = input_path.parent if input_path.is_file() else input_path
    detected = []
    for source in files:
        try:
            source_lang = detect_source_lang(source, localization_lines(read_localization_text(source))[:5])
        except Exception:
            continue
        if source_lang in allowed:
            detected.append((source, source_lang))
    detected.sort(key=lambda row: (source_language_priority(row[1], target_lang), str(row[0])))
    pairs = []
    planned = set()
    for source, source_lang in detected:
        relative = source.parent.relative_to(base_dir) if input_path.is_dir() else Path(".")
        target = output_path / remap_rel_dir(relative, target_lang) / rename_for_target(
            source, target_lang, source_lang)
        token = str(target.resolve())
        if token in planned:
            continue
        planned.add(token)
        pairs.append({"source_file":str(source), "target_file":str(target),
                      "source_language":source_lang, "target_language":target_lang})
    return pairs


def target_language_of_pair(pair: dict, default: str = DEFAULT_TARGET_LANG) -> str:
    """QA の組の翻訳先。組に書かれていなければ既定（日本語）。

    ファイルの見出しからは決めない：英語の localization（l_english）に日本語を書く旧式の日本語化 Mod があるため。
    """
    lang = str(pair.get("target_language") or "")
    return lang if lang in TARGET_LANGUAGES else default


def _discard_new_qa_output(source, target):
    # 修復中に原文・新規出力のどちらかが読めなくなった場合も削除しない。
    if target.exists():
        parse_localization_file(source, allow_notes=False)
        parse_localization_file(target, allow_notes=False)
        _delete_translation(target)


def auto_repair_qa_pairs(pairs: Iterable[dict], *, backup_root: Path,
                         model: str = DEFAULT_MODEL, url: str = DEFAULT_OLLAMA_URL,
                         provider: str = "Ollama", api_key: str = "", preset: str = "General",
                         glossary_path=None, controller: Optional[TranslationController] = None,
                         max_passes: int = 2, label: str = "manual_qa",
                         target_lang: str = DEFAULT_TARGET_LANG,
                         normalize_spacing: bool = True, extra_rules: str = "") -> dict:
    """Repair every error in QA pairs while isolating file failures."""
    dictionaries = {}
    backup_dir = create_qa_repair_backup_dir(Path(backup_root), label)
    results, failures = [], []
    spaces_removed = 0
    total_initial = total_final = total_warnings = total_notices = total_repaired = 0
    pair_list = list(pairs or [])
    interrupted = False
    for file_index,pair in enumerate(pair_list,1):
        source = Path(pair.get("source_file") or pair.get("source") or "")
        target = Path(pair.get("target_file") or pair.get("target") or "")
        source_lang = str(pair.get("source_language") or pair.get("lang") or "english")
        pair_target = target_language_of_pair(pair, target_lang)
        # Manual bulk repair still supports dictionaries for Japanese and Korean only.
        if pair_target not in dictionaries:
            base = glossary_path if pair_target in (DEFAULT_TARGET_LANG, "korean") else None
            dictionaries[pair_target] = _translation_dictionary(base, pair_target)
        pair_glossary, pair_term_meta = dictionaries[pair_target]
        created_target = False
        rollback_attempted = False
        try:
            if controller:
                controller.wait_if_paused()
                controller.notify(kind="qa_repair_progress",stage="file_start",file_no=file_index,
                                  file_total=len(pair_list),source_file=str(source),target_file=str(target))
            if not source.is_file():
                raise FileNotFoundError(i18n.t('u9.source_file_missing', source_path=source))
            if not target.exists():
                if problem := _source_problem(localization_lines(read_localization_text(source)), source):
                    raise ValueError(problem)
                target.parent.mkdir(parents=True, exist_ok=True)
                _replace_translation(target, text=f"\ufeffl_{pair_target}:\n")
                created_target = True
            result = qa_file_with_auto_repair(
                target, source, source_lang=source_lang,
                glossary=pair_glossary, term_meta=pair_term_meta,
                model=model, url=url, provider=provider, api_key=api_key, preset=preset,
                controller=controller, chinese_basis=(source_lang == "simp_chinese" and pair_target in CHINESE_BASIS_TARGETS),
                max_passes=max_passes, backup_dir=backup_dir,
                backup_relative_root=None,
                progress_context={"file_no":file_index,"file_total":len(pair_list)},
                target_lang=pair_target, normalize_spacing=normalize_spacing, extra_rules=extra_rules)
            if created_target and result.get("final_errors", 0) >= result.get("initial_errors", 0):
                rollback_attempted = True
                _discard_new_qa_output(source, target)
                result["rolled_back"] = True
                result["spaces_removed"] = 0
                result.setdefault("events", []).append({
                    "pass":result.get("repair_attempts",0), "key":"", "issue_type":"file",
                    "action":"rollback_created_output", "result":"removed",
                    "reason":i18n.t('u9.new_output_no_improvement'),
                })
            warnings = sum(1 for issue in result.get("issues", []) if issue.get("severity") == "warning")
            notices = sum(1 for issue in result.get("issues", []) if issue.get("severity") == "notice")
            row = {"source_file":str(source), "target_file":str(target),
                   "source_language":source_lang, "created_target":created_target,
                   "warnings":warnings, "notices":notices, **result}
            results.append(row)
            total_initial += int(result.get("initial_errors",0) or 0)
            total_final += int(result.get("final_errors",0) or 0)
            total_warnings += warnings
            total_notices += notices
            total_repaired += int(result.get("repaired",0) or 0)
            spaces_removed += result.get("spaces_removed", 0)
            if controller:
                controller.notify(kind="qa_repair_progress",stage="file_done",file_no=file_index,
                                  file_total=len(pair_list),source_file=str(source),target_file=str(target),
                                  initial_errors=int(result.get("initial_errors",0) or 0),
                                  final_errors=int(result.get("final_errors",0) or 0),
                                  repaired=int(result.get("repaired",0) or 0))
        except StopRequested:
            interrupted = True
            break
        except Exception as exc:
            if created_target and not rollback_attempted:
                try:
                    _discard_new_qa_output(source, target)
                except Exception as cleanup_error:
                    exc = cleanup_error
            failures.append({"source_file":str(source), "target_file":str(target),
                             "source_language":source_lang, "stage":"qa_auto_repair",
                             "error_type":type(exc).__name__, "message":str(exc), "message_parts": [ui_status.message_part("u9.exception_detail", detail=str(exc))],
                             "action":i18n.t('u9.skip_next_file')})
    return {
        "schema":2, "generated_at":time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "mode":"manual_auto_qa_repair", "backup_dir":str(backup_dir),"interrupted":interrupted,
        "summary":{"files":len(results)+len(failures), "completed_files":len(results),
                   "failed_files":len(failures), "initial_errors":total_initial,
                   "final_errors":total_final, "resolved_errors":max(0,total_initial-total_final),
                   "warnings":total_warnings, "notices":total_notices, "repaired_keys":total_repaired,
                   "spaces_removed":spaces_removed},
        "spaces_removed":spaces_removed,
        "files":results, "failures":failures,
    }



def _is_auto_glossary_source_candidate(text: str, source_lang: str) -> bool:
    plain = PROTECT_RE.sub('', text or '').strip()
    if not plain or len(plain) > 80:
        return False
    if source_lang == "english":
        words = re.findall(r"[A-Za-z][A-Za-z'\-]*", plain)
        return 1 <= len(words) <= 8 and not re.search(r"[.!?]\s", plain)
    if source_lang == "simp_chinese":
        han = re.findall(r"[\u4e00-\u9fff]", plain)
        return 1 <= len(han) <= 28 and plain.count('。') == 0 and plain.count('！') == 0 and plain.count('？') == 0
    return len(plain) <= 60


def glossary_source_languages(target_lang: str = "japanese") -> tuple:
    if target_lang == "japanese":
        return ("english", "simp_chinese")
    return tuple(sorted((lang for lang in KNOWN_SOURCE_LANGS if lang != target_lang),
                        key=lambda lang: source_language_priority(lang, target_lang)))


def _glossary_pair_priority(pair: dict, target_lang: str) -> int:
    try:
        language = parse_localization_file(Path(pair.get("source", "")))[0]
    except Exception:
        return 3
    return source_language_priority(language, target_lang)


def build_auto_glossary_candidates(pairs: Iterable[dict], target_lang: str = "japanese") -> List[dict]:
    """Build terminology candidates from aligned source/target localization files.

    Repeated short source labels/terms are grouped by their exact source wording.
    If existing target localization uses more than one wording, all variants and
    occurrence counts are retained so the UI can unify them later.
    """
    from collections import Counter, defaultdict
    grouped = defaultdict(Counter)
    langs = {}
    keys_by_source = defaultdict(list)
    seen = set()
    pair_list = list(pairs)
    if target_lang != "japanese":
        pair_list.sort(key=lambda pair: _glossary_pair_priority(pair, target_lang))
    for pair in pair_list:
        source = Path(pair.get("source", ""))
        target = Path(pair.get("target", ""))
        if not source.exists() or not target.exists():
            continue
        try:
            source_lang, source_entries, _ = parse_localization_file(source)
            target_language, target_entries, _ = parse_localization_file(target)
        except Exception:
            continue
        if source_lang not in glossary_source_languages(target_lang) or target_language != target_lang:
            continue
        for key, src in source_entries.items():
            identity = (str(target), key)
            if target_lang != "japanese" and identity in seen:
                continue
            dst = target_entries.get(key, "").strip()
            src = (src or "").strip()
            if src and dst:
                seen.add(identity)
            if not dst or not src or looks_untranslated(src, dst, source_lang, target_lang):
                continue
            if not _is_auto_glossary_source_candidate(src, source_lang):
                continue
            grouped[src][dst] += 1
            langs[src] = source_lang
            keys_by_source[src].append(key)
    out = []
    for src, counts in grouped.items():
        total = sum(counts.values())
        if total < 2:
            continue
        variants = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        preferred = variants[0][0]
        out.append({
            "source": src, "source_lang": langs.get(src, "english"),
            "preferred": preferred, "occurrences": total,
            "variants": [{"text": v, "count": c} for v, c in variants],
            "conflict": len(variants) > 1,
            "keys": keys_by_source[src][:30],
            "source_kind": "auto",
            "term_kind": _classify_glossary_term_kind(src, langs.get(src, "english"), keys_by_source[src][0], preferred, target_lang),
        })
    out.sort(key=lambda x: (not x["conflict"], -x["occurrences"], x["source"]))
    return out


def _is_probable_specific_glossary_term(key: str, source: str, target: str, source_lang: str,
                                       target_lang: str = "japanese") -> bool:
    """Conservative heuristic for names/titles that should not enter common-term mode.

    The filter intentionally errs on the side of keeping reusable terminology.  It
    mainly rejects obvious "proper-name + rank/title" forms such as "York Duke" /
    "ヨーク公爵" and name-like localization keys.
    """
    key_l = (key or "").lower()
    src = PROTECT_RE.sub('', source or '').strip()
    dst = PROTECT_RE.sub('', target or '').strip()

    # Explicit name-bearing keys. Avoid broad `_name` because many reusable UI
    # concepts also use that suffix; only reject strongly name-specific patterns.
    strong_key_markers = (
        'character_name', 'house_name', 'dynasty_name', 'title_name',
        'county_name', 'duchy_name', 'kingdom_name', 'empire_name',
        'barony_name', 'province_name', 'city_name', 'region_name',
        'nick_', 'nickname_', 'bookmark_character',
    )
    if any(m in key_l for m in strong_key_markers):
        return True

    # Japanese: keep the generic title itself, but reject a non-empty prefix plus
    # a rank/title suffix (e.g. "〇〇公爵", "〇〇軍管区長官").
    jp_titles = (
        '軍管区長官', '総督', '公爵', '女公爵', '侯爵', '伯爵', '女伯爵',
        '子爵', '男爵', '女男爵', '国王', '女王', '皇帝', '女帝', '族長',
        '大公', '公', '王子', '王女',
    )
    for suffix in jp_titles if target_lang == "japanese" else ():
        if dst != suffix and dst.endswith(suffix):
            prefix = dst[:-len(suffix)].strip(' ・·-—–')
            if prefix:
                return True

    # English equivalents. Generic "Duke" etc. remain; "Duke of X" and "X Duke"
    # are treated as name-bearing labels.
    if source_lang == 'english':
        title_words = r'(?:duke|duchess|count|countess|earl|marquess|marquis|baron|baroness|king|queen|emperor|empress|governor|strategos|satrap)'
        if re.search(rf'(?i)^\s*{title_words}\s+of\s+.+$', src):
            return True

    return False


_TERM_KIND_VERBS = {
    "increase", "decrease", "gain", "lose", "add", "remove", "enable", "disable",
    "unlock", "lock", "can", "cannot", "is", "are", "has", "have", "will", "do",
    "does", "get", "give", "take", "make", "build", "raise", "lower", "reduce",
    "improve", "start", "stop", "join", "leave", "declare", "accept", "refuse",
    "reject", "allow", "ban", "demand", "request", "send", "recruit", "grant",
    "revoke", "choose", "select", "open", "close", "show", "hide",
}
_TERM_KIND_FUNCTION_WORDS = {"to", "for", "per", "by", "with", "from", "into", "than", "if", "when", "while", "not"}
# 固有名詞（組織名・条約名など）の中で小文字のままでよい語。
_TITLE_CONNECTORS = {"of", "the", "and", "for", "in", "on", "at", "to", "a", "an", "de", "del", "della", "la", "le", "les",
                     "du", "des", "von", "van", "der", "den", "y", "e", "da", "do", "dos", "das", "und", "et", "di", "en", "i", "al", "el"}
# "Ltd."・"Jr."・"S.A."・"H.R.M." のような略語は、文の終わりの「.」ではない。
_ABBREVIATION_RE = re.compile(r"^(?:[A-Za-z]{1,4}\.){2,}$|^(?:Jr|Sr|Ltd|Co|Inc|Rev|Dr|Mr|Mrs|Ms|St|Gen|Col|Lt|Capt|Adm|Gov|Pres|Bros|No|Vol)\.$")
# 形容詞としても使う動詞。"Close Air Support"・"Lower Yangtze"・"Open Door Policy" のような名前の頭に来る。
_ADJECTIVE_VERBS = {"close", "lower", "open"}


def _is_title_case_name(words: List[str]) -> bool:
    """英語の各語が大文字で始まる（つなぎの語は小文字でよい）名詞句か。組織名・条約名・地名など。"""
    words = [w for w in words if w[:1].isalpha()]  # "2nd" のような数字で始まる語は見ない
    if not words or not (words[0][:1].isupper() or words[0] == "the"):
        return False
    capitalized = 0
    for word in words:
        if word[:1].isupper():
            capitalized += 1
        elif word.lower() not in _TITLE_CONNECTORS:
            return False
    # "Support for Infantry" のような UI の句と、"Cape to Cairo Railway" のような名前を分けるため、
    # for・to を含むときは大文字の語が3つ以上あるときだけ名前とみなす。
    if {"for", "to"} & {w.lower() for w in words}:
        return capitalized >= 3
    return capitalized >= (1 if words[0] == "the" else 2)


def _classify_glossary_term_kind(source: str, source_lang: str, key: str = "", target: str = "",
                                target_lang: str = "japanese") -> str:
    """自動生成の用語候補の種類（要望C）。proper＝固有名詞、term＝単語、phrase＝定型句。原文の側だけで決める。

    定型句の第一の目印は文の終わりの記号（出来事の選択肢の短い返事 "Great!"、"So be it." など）と変数。
    大文字で始まる語が並ぶ名前（"The League of Eight Provinces" など）は、長くても固有名詞にする。
    """
    text = (source or "").strip()
    if PROTECT_RE.search(text):
        return "phrase"
    plain = PROTECT_RE.sub('', text).strip()
    if plain.endswith(('.', '!', '?', '…', '。', '！', '？')) and not _ABBREVIATION_RE.match(plain):
        return "phrase"
    words = re.findall(r"[^\W\d_][\w'\-]*", plain)
    tokens = plain.split()
    if source_lang == "english":
        lowered = [word.lower() for word in words]
        if len(words) >= 2 and lowered[0] in _TERM_KIND_VERBS and not (
                lowered[0] in _ADJECTIVE_VERBS and _is_title_case_name(tokens)):
            return "phrase"
        if 2 <= len(tokens) <= 10 and _is_title_case_name(tokens):
            return "proper"
        if len(words) >= 4:
            return "phrase"
        if _TERM_KIND_FUNCTION_WORDS.intersection(lowered) or re.search(r"\d", plain):
            return "phrase"
    elif source_lang == "simp_chinese":
        if plain.startswith(("增加", "减少", "获得", "失去", "提高", "降低", "解锁", "允许", "禁止", "可以", "需要")):
            return "phrase"
    if _is_probable_specific_glossary_term(key, source, target, source_lang, target_lang):
        return "proper"
    return "term"


def build_import_glossary_candidates_from_records(records: Iterable[dict], source_kind: str = "import",
                                                   mode: str = "common", target_lang: str = "japanese") -> List[dict]:
    """Build imported glossary candidates from already key-aligned records.

    mode="common": keep short reusable terms and filter obvious proper-name labels.
    mode="all": retain every usable aligned source->target pair.
    """
    from collections import Counter, defaultdict
    grouped = defaultdict(Counter)
    langs = {}
    keys_by_source = defaultdict(list)
    mode = 'all' if mode == 'all' else 'common'

    for rec in records:
        key = str(rec.get('key', ''))
        src = str(rec.get('source_text', '') or '').strip()
        dst = str(rec.get('target_text', '') or '').strip()
        source_lang = str(rec.get('source_lang', 'english') or 'english')
        if source_lang not in glossary_source_languages(target_lang):
            continue
        if not src or not dst or looks_untranslated(src, dst, source_lang, target_lang):
            continue
        if mode == 'common':
            if not _is_auto_glossary_source_candidate(src, source_lang):
                continue
            if _is_probable_specific_glossary_term(key, src, dst, source_lang, target_lang):
                continue
        grouped[src][dst] += 1
        langs[src] = source_lang
        keys_by_source[src].append(key)

    out = []
    for src, counts in grouped.items():
        variants = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        if not variants:
            continue
        out.append({
            'source': src,
            'source_lang': langs.get(src, 'english'),
            'preferred': variants[0][0],
            'occurrences': sum(counts.values()),
            'variants': [{'text': v, 'count': c} for v, c in variants],
            'conflict': len(variants) > 1,
            'keys': keys_by_source[src][:30],
            'source_kind': source_kind,
        })
    out.sort(key=lambda x: (not x['conflict'], -x['occurrences'], x['source']))
    return out


def build_import_glossary_candidates(pairs: Iterable[dict], source_kind: str = "import",
                                     mode: str = "common", target_lang: str = "japanese") -> List[dict]:
    """Build glossary candidates from aligned localization file pairs."""
    records = []
    seen = set()
    pair_list = list(pairs)
    if target_lang != "japanese":
        pair_list.sort(key=lambda pair: _glossary_pair_priority(pair, target_lang))
    for pair in pair_list:
        source = Path(pair.get("source", ""))
        target = Path(pair.get("target", ""))
        if not source.exists() or not target.exists():
            continue
        try:
            source_lang, source_entries, _ = parse_localization_file(source)
            target_language, target_entries, _ = parse_localization_file(target)
        except Exception:
            continue
        if source_lang not in glossary_source_languages(target_lang) or target_language != target_lang:
            continue
        for key, src in source_entries.items():
            if key not in target_entries:
                continue
            identity = (str(target), key)
            if target_lang != "japanese" and identity in seen:
                continue
            seen.add(identity)
            records.append({
                'key': key,
                'source_text': src,
                'target_text': target_entries.get(key, ''),
                'source_lang': source_lang,
            })
    return build_import_glossary_candidates_from_records(records, source_kind=source_kind, mode=mode,
                                                         target_lang=target_lang)

def resolve_auto_glossary_conflicts(provider: str, url: str, model: str, candidates: List[dict],
                                      preset: str = "General", api_key: str = "",
                                      controller: Optional[TranslationController] = None) -> List[dict]:
    """Ask the configured LLM for one preferred Japanese wording per conflicting term.

    Failure is non-fatal: the frequency-based preferred wording remains in place.
    """
    conflicts = [c for c in candidates if c.get("conflict") and c.get("term_kind") != "phrase"][:80]
    if not conflicts or not model:
        return candidates
    payload = [{
        "source": c["source"], "source_lang": c.get("source_lang", "english"),
        "variants": c.get("variants", [])
    } for c in conflicts]
    system = """あなたはParadoxゲーム日本語ローカライズの用語統一担当です。
同じ原語に複数の日本語訳が使われています。各原語について、既存候補から最も自然で一貫した訳語を1つ選ぶか、明らかに改善できる場合だけ短い新しい訳語を提案してください。
文全体ではなく用語・短いラベルとして扱い、ゲーム変数や記号は変更しません。
出力はJSON配列のみ。各要素は {"source":"...","preferred":"..."} としてください。"""
    user = json.dumps({"preset": preset, "items": payload}, ensure_ascii=False)
    try:
        raw = call_llm_raw(provider, url, model, user, system, controller=controller, temperature=0.1, api_key=api_key)
        m = re.search(r'\[.*\]', raw, re.S)
        data = json.loads(m.group(0) if m else raw)
        resolved = {str(x.get("source")): str(x.get("preferred", "")).strip() for x in data if isinstance(x, dict)}
        for c in candidates:
            val = resolved.get(c.get("source", ""))
            if val:
                c["preferred"] = val
                c["llm_resolved"] = True
    except Exception:
        pass
    return candidates


def glossary_variants_path(glossary_path: Path) -> Path:
    glossary_path = Path(glossary_path)
    return glossary_path.with_name(glossary_path.stem + "_variants.json")


def load_glossary_term_meta(glossary_path: Path) -> dict:
    metadata = load_json(glossary_variants_path(glossary_path), {})
    return metadata if isinstance(metadata, dict) else {}


def is_paratranz_glossary(data) -> bool:
    return isinstance(data, list) and all(
        isinstance(item, dict) and "term" in item and "translation" in item
        for item in data
    )


def classify_paratranz_glossary(items: list) -> dict:
    """Classify entries before importing; counts are exclusive by rule priority.

    terms counts all accepted keys, including variants. spaces_fixed and
    duplicates count source occurrences, including variants.
    """
    if not is_paratranz_glossary(items):
        raise ValueError(i18n.t('u9.not_paratranz_glossary'))
    result = {"terms": {}, "meta": {}, "rules": [], "short_terms": [], "note_rules": []}
    counts = dict.fromkeys(("items", "terms", "from_variants", "rules", "affixes", "symbols",
                           "short_terms", "spaces_fixed", "duplicates", "note_rules"), 0)
    counts["items"] = len(items)
    seen = set()

    def add_source(raw, item, variant_of=None):
        if not isinstance(raw, str) or not raw.strip() or not isinstance(item["translation"], str):
            raise ValueError(i18n.t('u9.paratranz_strings_required'))
        source = raw.strip()
        counts["spaces_fixed"] += int(source != raw)
        if source in seen:
            counts["duplicates"] += 1
            return
        seen.add(source)
        translation = item["translation"]
        note = item.get("note", "")
        note = note if isinstance(note, str) else ""
        entry = {"term": source, "translation": translation, "note": note}
        if translation.startswith("※"):
            category, reason = "rules", i18n.t('u9.paratranz_rule_item')
        elif source.startswith("-") or source.endswith("-"):
            category, reason = "affixes", i18n.t('u9.paratranz_affix_item')
        elif not any(character.isalnum() and re.fullmatch(
                r"[A-Za-z0-9\u1100-\u11ff\u3000-\u312f\u3130-\u318f\u31a0-\u31bf"
                r"\u31f0-\u31ff\u3400-\u4dbf\u4e00-\u9fff\ua960-\ua97f\uac00-\ud7ff"
                r"\uf900-\ufaff\uff66-\uffdc\U00020000-\U000323af]", character) for character in source):
            category, reason = "symbols", i18n.t('u9.paratranz_symbol_item')
        else:
            category, reason = None, None
        if category:
            counts[category] += 1
            result["rules"].append({**entry, "reason": reason})
            return
        result["terms"][source] = translation
        result["meta"][source] = {
            "source_kind": "import:paratranz", "paratranz_id": item.get("id"),
            "note": note, "pos": item.get("pos", ""),
            "case_sensitive": item.get("caseSensitive", False),
            "variant_of": variant_of, "project": item.get("project"),
        }
        counts["terms"] += 1
        counts["from_variants"] += int(variant_of is not None)
        if re.fullmatch(r"[A-Za-z]{1,2}", source):
            result["short_terms"].append(entry)
            counts["short_terms"] += 1
        if any(word in note for word in ("ルール", "入れないように", "しないように", "禁止")):
            result["note_rules"].append({**entry, "reason": i18n.t('u9.paratranz_note_rule')})
            counts["note_rules"] += 1

    for item in items:
        add_source(item["term"], item)
        variants = item.get("variants") or []  # ParaTranz は variants が無い語を null で書き出す
        if not isinstance(variants, list):
            variants = []
        for variant in variants:
            if isinstance(variant, str) and variant.strip():
                add_source(variant, item, item["term"].strip())
    result["counts"] = counts
    return result


def glossary_notation_rules_path(glossary_path: Path) -> Path:
    glossary_path = Path(glossary_path)
    return glossary_path.with_name(glossary_path.stem + "_notation_rules.json")


def _read_import_sidecar(path):
    try:
        text, _ = decode_text_bytes(path.read_bytes())
        data = json.loads(text)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(i18n.t("u4.unreadable_glossary")) from exc
    if not isinstance(data, dict):
        raise ValueError(i18n.t("u4.unreadable_glossary"))
    return data


def _import_variants(path):
    variants = _read_import_sidecar(glossary_variants_path(path))
    if any(not isinstance(row, dict) for row in variants.values()):
        raise ValueError(i18n.t("u9.invalid_terms_sidecar"))
    return variants


def save_paratranz_import(glossary_path, classified, mode) -> dict:
    if mode not in ("merge", "replace"):
        raise ValueError(i18n.t('u9.import_mode_required'))
    glossary_path = Path(glossary_path)
    with _JSON_SAVE_LOCK:
        problem = glossary_file_problem(glossary_path)
        if problem:
            raise ValueError(problem + i18n.t('u9.unsupported_overwrite'))
        existing = load_glossary(glossary_path)
        glossary = dict(existing) if mode == "merge" else {}
        metadata = _import_variants(glossary_path)
        if mode == "replace":
            metadata = {source: value for source, value in metadata.items() if source in classified["terms"]}
        added, updated, conflicts = [], [], []
        for source, translation in classified["terms"].items():
            if mode == "merge" and source in existing and existing[source] != translation:
                conflicts.append({"term": source, "existing": existing[source], "incoming": translation})
                continue
            if source not in existing:
                added.append(source)
            elif existing[source] != translation:
                updated.append(source)
            glossary[source] = translation
            previous = metadata.get(source, {})
            metadata[source] = {**(previous if isinstance(previous, dict) else {}), **classified["meta"][source]}
        rules_path = glossary_notation_rules_path(glossary_path)
        notation = _read_import_sidecar(rules_path)
        if any(not isinstance(notation.get(key, []), list) for key in ("rules", "note_rules")):
            raise ValueError(i18n.t('u9.invalid_rules_sidecar'))
        if mode == "replace":
            notation = {}
        for key in ("rules", "note_rules"):
            entries = list(notation.get(key, []))
            for entry in classified[key]:
                if entry not in entries:
                    entries.append(entry)
            notation[key] = entries
        save_glossary(glossary_path, glossary, preserve_raw=(mode == "merge"))
        save_json(glossary_variants_path(glossary_path), metadata)
        save_json(rules_path, notation)
    return {"added": added, "updated": updated, "conflicts": conflicts,
            "counts": {"added": len(added), "updated": len(updated), "conflicts": len(conflicts)}}


def save_auto_glossary_candidates(glossary_path: Path, candidates: List[dict], preserve_existing: bool = True,
                                  include_phrases: bool = False) -> dict:
    """Merge generated terminology into the normal glossary and save variant metadata."""
    glossary_path = Path(glossary_path)
    glossary = load_glossary(glossary_path) if preserve_existing else {}
    variants = _import_variants(glossary_path)
    added = 0
    conflicts = 0
    term_kind_counts = {"proper": 0, "term": 0, "phrase": 0}
    for c in candidates:
        src = str(c.get("source", "")).strip()
        preferred = str(c.get("preferred", "")).strip()
        if not src or not preferred:
            continue
        term_kind = c.get("term_kind", "")
        if term_kind in term_kind_counts:
            term_kind_counts[term_kind] += 1
        existed = src in glossary
        was_generated = src in variants
        if not existed:
            if term_kind != "phrase" or include_phrases:
                glossary[src] = preferred
                added += 1
        else:
            preferred = glossary[src]
        # A manually registered term must remain a manual term. Automatic generation
        # and imports may use it as the preferred wording, but must not move it to
        # the generated/imported group merely by creating variant metadata.
        if preserve_existing and existed and not was_generated:
            continue
        if c.get("conflict"):
            conflicts += 1
        variants[src] = {
            "preferred": preferred,
            "variants": [x.get("text", "") for x in c.get("variants", []) if x.get("text")],
            "counts": {x.get("text", ""): int(x.get("count", 0)) for x in c.get("variants", []) if x.get("text")},
            "source_lang": c.get("source_lang", ""),
            "occurrences": int(c.get("occurrences", 0)),
            "source_kind": c.get("source_kind", "auto"),
            "term_kind": term_kind,
        }
    save_glossary(glossary_path, glossary, preserve_raw=preserve_existing)
    save_json(glossary_variants_path(glossary_path), variants)
    return {"added": added, "total": len(candidates), "conflicts": conflicts, "glossary_size": len(glossary),
            "term_kind_counts": term_kind_counts, "include_phrases": include_phrases}


def bulk_unify_qa_terms(target_path: Path, source_path: Path, glossary_path: Path) -> dict:
    """Replace known inconsistent Japanese variants with glossary-preferred wording.

    Exact-source candidates are replaced as a whole value. For ordinary glossary
    substring rules, known variant substrings are replaced conservatively.
    """
    target_path = Path(target_path); source_path = Path(source_path); glossary_path = Path(glossary_path)
    source_lang, source_entries, _ = parse_localization_file(source_path)
    _, target_entries, _ = parse_localization_file(target_path)
    glossary, meta = _translation_dictionary(glossary_path, DEFAULT_TARGET_LANG)
    changed = {}
    skipped = 0
    for key, src in source_entries.items():
        if key not in target_entries:
            continue
        value = target_entries[key]
        new_value = value
        matched_terms = set(match_glossary_terms(glossary, src, fold_case=False, term_meta=meta))
        for src_term, preferred in glossary.items():
            if not src_term or not preferred or src_term not in matched_terms:
                continue
            if preferred in new_value:
                continue
            info = meta.get(src_term, {}) if isinstance(meta.get(src_term, {}), dict) else {}
            variants = [v for v in info.get("variants", []) if v and v != preferred]
            if src.strip() == src_term.strip() and variants and new_value in variants:
                new_value = preferred
                continue
            replaced = False
            for variant in sorted(variants, key=len, reverse=True):
                if variant in new_value:
                    new_value = new_value.replace(variant, preferred)
                    replaced = True
            if not replaced and preferred not in new_value:
                skipped += 1
        if new_value != value:
            changed[key] = new_value
    if changed:
        upsert_localization_values(target_path, changed)
    return {"changed": len(changed), "skipped": skipped, "source_lang": source_lang}

def proofread_text(url: str, model: str, text: str, source_text: str = "",
                   glossary: Optional[dict] = None, preset: str = "General",
                   provider: str = "Ollama", api_key: str = "",
                   controller: Optional[TranslationController] = None,
                   target_lang: str = DEFAULT_TARGET_LANG) -> str:
    protected, tokens = protect_text(text)
    glossary_text = "\n".join(f"{k}=>{v}" for k,v in (glossary or {}).items())
    if (target_lang or DEFAULT_TARGET_LANG) != DEFAULT_TARGET_LANG:
        target_name = target_language_name(target_lang)
        system = f"""You are a proofreader for the {target_name} localization of a Paradox game. Fix only typos, missing words, grammar mistakes, duplicated words and unnatural {target_name}.
Do not change the meaning, and never change placeholders such as @@0@@. Reply with the corrected text only.
Game context: {GAME_PRESETS_EN.get(preset, GAME_PRESETS_EN['General'])}
Glossary:\n{glossary_text}"""
        user = (f"Source for reference: {PROTECT_RE.sub('[VAR]', source_text)}\n{target_name}: {protected}"
                if source_text else protected)
        raw = call_llm_raw(provider, url, model, user, system, api_key=api_key, controller=controller)
        return restore_text(raw.strip().strip('`').strip(), tokens)
    system = f"""あなたはParadoxゲーム日本語ローカライズの校正者です。誤字、脱字、助詞、重複、不自然な日本語だけを修正してください。
意味を勝手に変えず、@@0@@ 等のプレースホルダは絶対に変更しないでください。回答は修正後本文だけ。
プリセット: {GAME_PRESETS.get(preset, GAME_PRESETS['General'])}
用語集:\n{glossary_text}"""
    user = f"原文参考: {PROTECT_RE.sub('[VAR]', source_text)}\n日本語: {protected}" if source_text else protected
    raw = call_llm_raw(provider, url, model, user, system, api_key=api_key, controller=controller)
    return restore_text(raw.strip().strip('`').strip(), tokens)


def _update_last_rows(path, lines, pending, *, allow_notes=False):
    require_no_review(path)
    rows = scan_localization_lines(lines, allow_notes=allow_notes).require_complete(path)
    # parse_localization_file retains the last parsed occurrence of each key.
    for index in range(len(lines) - 1, -1, -1):
        if not pending:
            break
        m = rows[index]
        if m and (key := m.group("key").strip()) in pending:
            escaped = escape_localization_value(pending.pop(key))
            lines[index] = f'{m.group("indent")}{m.group("key")}: {m.group("version") or ""}"{escaped}"{m.group("trailing") or ""}'


@translation_write()
def update_localization_value(path: Path, key: str, new_value: str) -> bool:
    lines = localization_lines(read_localization_text(Path(path)))
    pending = {key: new_value}
    _update_last_rows(path, lines, pending)
    if pending:
        return False
    _replace_translation(Path(path), text="\ufeff" + "\n".join(lines) + "\n")
    return True


def compare_localization_entries(source_entries: Dict[str, str], target_entries: Dict[str, str], source_lang: str = "english",
                                 target_lang: str = DEFAULT_TARGET_LANG) -> List[dict]:
    """Compare source/target localization dictionaries key-by-key."""
    rows = []
    for key in sorted(set(source_entries) | set(target_entries)):
        src = source_entries.get(key, "")
        dst = target_entries.get(key, "")
        if key not in target_entries:
            status = "missing"
            message_part = ui_status.message_part("u9.comparison_missing." + target_lang)
            message = i18n.t('u9.comparison_missing', target_name=i18n.t("lang." + target_lang))
        elif key not in source_entries:
            status = "extra"
            message_part = ui_status.message_part("u9.comparison_extra." + target_lang)
            message = i18n.t('u9.comparison_extra', target_name=i18n.t("lang." + target_lang))
        elif unusable_translation(src, dst, source_lang, target_lang):
            status = "untranslated"
            message_part = ui_status.message_part('u9.comparison_untranslated')
            message = ui_status.build_message([message_part])
        else:
            status = "ok"
            message_part = ui_status.message_part('u9.comparison_ok')
            message = ui_status.build_message([message_part])
        rows.append({"key": key, "status": status, "message": message, "message_parts": [message_part], "source": src, "target": dst})
    return rows



def run_chinese_basis_translation(input_path, output_path, model=DEFAULT_MODEL, url=DEFAULT_OLLAMA_URL,
                                  target_lang=DEFAULT_TARGET_LANG, workers=1, batch_size=40,
                                  cache_path=None, controller: Optional[TranslationController] = None,
                                  glossary_path=None, preset="General", auto_qa=True,
                                  provider="Ollama", api_key="", qa_backup_root=None,
                                  qa_repair_max_passes=2, normalize_spacing: bool = True, *, extra_rules: str = "",
                                  review_keys: Optional[set] = None):
    """Translate only Simplified Chinese localization using Chinese wording as the terminology basis."""
    target_lang = target_lang or DEFAULT_TARGET_LANG
    if target_lang not in CHINESE_BASIS_TARGETS:
        raise ValueError("Chinese-basis translation supports only Japanese and Korean")
    input_path = Path(input_path)
    output_path = Path(output_path)
    output_path.mkdir(parents=True, exist_ok=True)
    cache_file = Path(cache_path) if cache_path else output_path / "chinese_basis_translate_cache.json"
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache = load_cache(cache_file)
    completed_sources = set()
    previous_files = load_source_manifest(cache_file)
    previous_files = previous_files.get("files", {}) if isinstance(previous_files, dict) else {}
    quote_reviews = 0
    # 呼出元の同一キュー内だけで共有する。永続キャッシュには書き込まない。
    if review_keys is None:
        review_keys = set()
    current_manifest = build_source_manifest_for_language(input_path, "simp_chinese")
    if target_lang != DEFAULT_TARGET_LANG:
        current_manifest["target_lang"] = target_lang
    confirmed = getattr(controller, "confirmed_dictionaries", None)
    glossary, term_meta = (confirmed[target_lang] if confirmed else
                           _translation_dictionary(glossary_path, target_lang, resolved=True))

    files = gather_yml_files(input_path)
    base_dir = input_path.parent if input_path.is_file() else input_path
    chinese_files = []
    unreadable = []
    invalid_files = {}
    skipped = 0
    for f in files:
        try:
            lines = localization_lines(read_localization_text(f))
        except Exception as exc:
            # 読めず言語不明のファイルは黙って除外しない。別言語と分かる場合だけ除外する。
            other_languages = set(KNOWN_SOURCE_LANGS) - {"simp_chinese"}
            if any(f"_l_{lang}" in f.name.lower() or lang in f.parts for lang in other_languages):
                continue
            message = redact_sensitive_obj(str(exc))
        else:
            problem, rows = _source_issue(lines)
            if detect_source_lang(f, lines[:5]) != "simp_chinese" and not (
                    problem and "simp_chinese" in f.parts):
                continue
            if rows:
                invalid_files[f] = invalid_source_message(f, rows)
            # 見出し以外に項目が全くない破損ファイルを翻訳対象に数えない。
            if not problem or (rows and any(":" in line.partition("#")[0] and
                                            not HEADER_PATTERN.fullmatch(line.partition("#")[0])
                                            for line in lines)):
                chinese_files.append(f)
                continue
            message = invalid_files.get(f) or i18n.t(problem)
            if problem == "u9.empty_source":
                print(f"{f}: {message}")
                continue
        unreadable.append(f)
        skipped += 1
        print(f"{f}: {message}")
        if controller:
            controller.notify(kind="file_error", file=str(f), message=message, skipped=True)
    if not chinese_files:
        raise RuntimeError(i18n.t('u9.no_chinese_yaml'))

    total_jobs = total_failed = processed = spaces_removed = 0
    qa_errors = qa_warnings = qa_notices = 0
    qa_report = []
    qa_repaired = 0
    qa_repair_events = []
    qa_backup_dir = (create_qa_repair_backup_dir(Path(qa_backup_root), "chinese_basis_translation")
                     if auto_qa and qa_backup_root else None)
    destinations = _preferred_sources([(f, "simp_chinese") for f in chinese_files + unreadable],
                                      base_dir, output_path, target_lang, invalid_files)
    try:
        for i, f in enumerate(chinese_files, 1):
            if controller:
                controller.wait_if_paused()
            out = destinations[f]
            if f in invalid_files:
                skipped += 1
                message = invalid_files[f]
                print(message)
                if controller:
                    controller.notify(kind="file_error", file=str(f), message=message, skipped=True,
                                      source_error=invalid_files.get(f))
                continue
            stats = process_file(
                f, out, url, model, target_lang, cache, workers, True,
                batch_size, controller, glossary, preset, None, False,
                cache_file, i, len(chinese_files), provider, api_key, True,
                normalize_spacing=normalize_spacing, extra_rules=extra_rules, term_meta=term_meta,
                review_keys=review_keys, previous_keys=previous_files.get(str(f.relative_to(base_dir)), {}).get("keys"))
            quote_reviews += stats.get("quote_reviews", 0)
            if not stats["failed"] and not stats.get("quote_reviews"):
                completed_sources.add(str(f.relative_to(base_dir)))
            processed += 1
            total_jobs += stats["jobs"]
            total_failed += stats["failed"]
            spaces_removed += stats.get("spaces_removed", 0)
            save_cache(cache_file, cache)
            if auto_qa and not stats.get("preserved_existing") and not stats.get("manual_review") and out.exists():
                qa_terms, qa_meta = _qa_glossary(controller, target_lang, glossary, term_meta)
                qa_result = qa_file_with_auto_repair(
                    out, f, source_lang="simp_chinese", glossary=qa_terms,
                    model=model, url=url, provider=provider, api_key=api_key, preset=preset,
                    controller=controller, chinese_basis=True, max_passes=qa_repair_max_passes,
                    backup_dir=qa_backup_dir, backup_relative_root=output_path,
                    normalize_spacing=normalize_spacing, target_lang=target_lang, extra_rules=extra_rules, term_meta=qa_meta)
                issues = qa_result["issues"]
                spaces_removed += qa_result.get("spaces_removed", 0)
                severe = sum(1 for x in issues if x["severity"] == "error")
                warn = sum(1 for x in issues if x["severity"] == "warning")
                notice = sum(1 for x in issues if x["severity"] == "notice")
                qa_errors += severe
                qa_warnings += warn
                qa_notices += notice
                qa_repaired += int(qa_result.get("repaired", 0) or 0)
                qa_repair_events.extend({"source_file":str(f), "target_file":str(out), **event}
                                        for event in qa_result.get("events", []))
                for issue in issues:
                    qa_report.append({"source_file": str(f), "target_file": str(out), **issue})
                print(i18n.t('u9.chinese_qa_summary', error_count=severe, warning_count=warn, notice_count=notice, repaired_count=qa_result.get('repaired',0), repair_attempts=qa_result.get('repair_attempts',0)))
            if controller:
                if stats.get("preserved_existing"):
                    controller.notify(kind="file_preserved", message=i18n.t(
                        "u9.output_preserved", path=str(out), saved=stats["saved_jobs"],
                        failed=stats["failed"]))
                else:
                    controller.notify(kind="file_done", file=str(f), file_no=i, file_total=len(chinese_files))
                if controller.stop_event.is_set():
                    raise StopRequested()
    except StopRequested:
        save_cache(cache_file, cache)
        _save_partial_manifest(cache_file, current_manifest, completed_sources)
        return {"interrupted": True, "processed_files": processed, "jobs": total_jobs, "failed": total_failed, "skipped": skipped, "cache": str(cache_file),
        "spaces_removed": spaces_removed,
                "qa_errors": qa_errors, "qa_warnings": qa_warnings, "qa_notices": qa_notices}
    if not quote_reviews and not total_failed and not skipped:
        save_source_manifest(cache_file, current_manifest)
    else:
        _save_partial_manifest(cache_file, current_manifest, completed_sources)
    qa_report_path = output_path / "chinese_basis_qa_report.json"
    if auto_qa:
        save_json(qa_report_path, {
            "schema":2, "generated_at":time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "mode":"chinese_basis_auto_qa_repair", "source_language":"simp_chinese",
            "backup_dir":str(qa_backup_dir or ""),
            "summary":{"errors":qa_errors, "warnings":qa_warnings, "notices":qa_notices, "repaired_keys":qa_repaired,
                       "repair_events":len(qa_repair_events)},
            "issues":qa_report, "repair_events":qa_repair_events,
        })
    print(i18n.t('u9.chinese_spaces_removed', count=spaces_removed))
    return {"interrupted": False, "quote_reviews": quote_reviews, "processed_files": processed, "jobs": total_jobs, "failed": total_failed, "skipped": skipped, "cache": str(cache_file), "output": str(output_path),
    "spaces_removed": spaces_removed,
            "qa_errors": qa_errors, "qa_warnings": qa_warnings, "qa_notices":qa_notices, "qa_repaired":qa_repaired,
            "qa_report": str(qa_report_path) if auto_qa else "", "qa_backup":str(qa_backup_dir or "")}


def qa_translation_output(input_path: Path, output_path: Path, glossary_path=None, target_lang: str = DEFAULT_TARGET_LANG) -> dict:
    """Run QA against an existing normal translation output tree.

    The file mapping intentionally mirrors ``run_translation`` so a queue item can
    be checked again after translation without loading files manually in the QA tab.
    English and Simplified Chinese sources are compared source-aware; Japanese
    repair inputs are checked as Japanese output without treating the original
    Japanese text as an untranslated source.
    """
    input_path = Path(input_path)
    output_path = Path(output_path)
    glossary, _ = _translation_dictionary(glossary_path, target_lang, resolved=True)
    files = gather_yml_files(input_path)
    base_dir = input_path.parent if input_path.is_file() else input_path
    issues_all = []
    checked = 0
    missing_outputs = 0
    syntax_detected = 0
    syntax_repaired = 0
    syntax_unresolved = 0
    planned = set()
    detected = []
    for f in files:
        try:
            detected.append((f, detect_source_lang(f, localization_lines(read_localization_text(f))[:5])))
        except Exception:
            continue
    detected.sort(key=lambda row: (source_language_priority(row[1], target_lang), str(row[0])))
    for f, source_lang in detected:
        rel = f.parent.relative_to(base_dir) if input_path.is_dir() else Path(".")
        out = output_path / remap_rel_dir(rel, target_lang) / rename_for_target(f, target_lang, source_lang)
        out_key = str(out.resolve())
        if out_key in planned:
            continue
        planned.add(out_key)
        if not out.exists():
            missing_outputs += 1
            try:
                _, src_entries, _ = parse_localization_file(f)
            except Exception:
                src_entries = {}
            for key in src_entries:
                issues_all.append({"source_file": str(f), "target_file": str(out), "key": key, "severity": "error", "type": "missing_output", "message": i18n.t('u9.missing_output', target_name=i18n.t("lang." + target_lang)), "message_parts": [ui_status.message_part('u9.missing_output', target_name=i18n.t("lang." + target_lang))], "value": ""})
            continue
        checked += 1
        source_ref = None if source_lang == target_lang else f
        qa_result = qa_file_with_syntax_repair(out, source_ref, source_lang=source_lang, glossary=glossary,
                                               target_lang=target_lang)
        syntax_detected += qa_result["syntax_detected"]
        syntax_repaired += qa_result["syntax_repaired"]
        syntax_unresolved += qa_result["syntax_unresolved"]
        for issue in qa_result["issues"]:
            issues_all.append({"source_file": str(f), "target_file": str(out), **issue})
    errors = sum(1 for x in issues_all if x.get("severity") == "error")
    warnings = sum(1 for x in issues_all if x.get("severity") == "warning")
    notices = sum(1 for x in issues_all if x.get("severity") == "notice")
    return {"checked_files": checked, "missing_outputs": missing_outputs, "errors": errors, "warnings": warnings, "notices":notices,
            "syntax_detected": syntax_detected, "syntax_repaired": syntax_repaired, "syntax_unresolved": syntax_unresolved,
            "issues": issues_all}


def qa_chinese_basis_translation(input_path: Path, output_path: Path, glossary_path=None,
                                target_lang: str = DEFAULT_TARGET_LANG) -> dict:
    """Run Chinese-source-aware QA against an existing Chinese-basis translation output."""
    if target_lang not in CHINESE_BASIS_TARGETS:
        raise ValueError("Chinese-basis translation supports only Japanese and Korean")
    input_path = Path(input_path)
    output_path = Path(output_path)
    glossary, _ = _translation_dictionary(glossary_path, target_lang, resolved=True)
    files = gather_yml_files(input_path)
    base_dir = input_path.parent if input_path.is_file() else input_path
    issues_all = []
    checked = 0
    missing_outputs = 0
    syntax_detected = 0
    syntax_repaired = 0
    syntax_unresolved = 0
    for f in files:
        try:
            lang = detect_source_lang(f, localization_lines(read_localization_text(f))[:5])
        except Exception:
            continue
        if lang != "simp_chinese":
            continue
        rel = f.parent.relative_to(base_dir) if input_path.is_dir() else Path(".")
        out = output_path / remap_rel_dir(rel, target_lang) / rename_for_target(f, target_lang, "simp_chinese")
        if not out.exists():
            missing_outputs += 1
            try:
                _, src_entries, _ = parse_localization_file(f)
            except Exception:
                src_entries = {}
            for key in src_entries:
                issues_all.append({"source_file": str(f), "target_file": str(out), "key": key, "severity": "error", "type": "missing_output", "message": i18n.t('u9.missing_japanese_output', target_name=i18n.t("lang." + target_lang)), "message_parts": [ui_status.message_part('u9.missing_japanese_output', target_name=i18n.t("lang." + target_lang))], "value": ""})
            continue
        checked += 1
        qa_result = qa_file_with_syntax_repair(out, f, source_lang="simp_chinese", glossary=glossary,
                                             target_lang=target_lang)
        syntax_detected += qa_result["syntax_detected"]
        syntax_repaired += qa_result["syntax_repaired"]
        syntax_unresolved += qa_result["syntax_unresolved"]
        for issue in qa_result["issues"]:
            issues_all.append({"source_file": str(f), "target_file": str(out), **issue})
    errors = sum(1 for x in issues_all if x.get("severity") == "error")
    warnings = sum(1 for x in issues_all if x.get("severity") == "warning")
    notices = sum(1 for x in issues_all if x.get("severity") == "notice")
    return {"checked_files": checked, "missing_outputs": missing_outputs, "errors": errors, "warnings": warnings, "notices":notices,
            "syntax_detected": syntax_detected, "syntax_repaired": syntax_repaired, "syntax_unresolved": syntax_unresolved,
            "issues": issues_all}


def translate_single_text(url: str, model: str, text: str, source_lang: str = "english",
                          glossary: Optional[dict] = None, preset: str = "General",
                          provider: str = "Ollama", api_key: str = "",
                          controller: Optional[TranslationController] = None,
                          chinese_basis: bool = False, target_lang: str = DEFAULT_TARGET_LANG, *, extra_rules: str = "", term_meta: Optional[dict] = None) -> str:
    """Translate one localization value while preserving Paradox tokens."""
    protected, tokens = protect_text(text)
    job = {"value": text, "protected": protected, "tokens": tokens}
    out = translate_batch(url, model, [job], source_lang, glossary=glossary, preset=preset,
                          dual_source=False, controller=controller, provider=provider, api_key=api_key,
                          chinese_basis=chinese_basis, target_lang=target_lang, extra_rules=extra_rules, term_meta=term_meta)[0]
    return restore_text(out, tokens)


@translation_write()
def upsert_localization_values(path: Path, values: Dict[str, str], target_lang: str = "japanese", *, allow_notes=False) -> int:
    """Update existing keys and append missing keys to a Paradox localization YAML file."""
    path = Path(path)
    if not values:
        return 0
    if path.exists():
        raw = read_localization_text(path)
        lines = localization_lines(raw)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [f"l_{target_lang}:"]
    pending = dict(values)
    out = lines
    _update_last_rows(path, out, pending, allow_notes=allow_notes)
    changed = len(values) - len(pending)
    if pending:
        if not out:
            out.append(f"l_{target_lang}:")
        for key, val in pending.items():
            escaped = escape_localization_value(val)
            out.append(f' {key}: "{escaped}"')
            changed += 1
    _replace_translation(path, text="\ufeff" + "\n".join(out) + "\n")
    return changed

# ---------------------------------------------------------------------------
# Mod-level translation availability research
# ---------------------------------------------------------------------------

def detect_mod_name(mod_root: Path) -> str:
    """Best-effort display name for a Paradox mod directory."""
    mod_root = Path(mod_root)
    candidates = []
    if mod_root.is_dir():
        descriptor = mod_root / "descriptor.mod"
        if descriptor.exists():
            candidates.append(descriptor)
        candidates.extend(sorted(mod_root.glob("*.mod"))[:5])
    for p in candidates:
        try:
            text = read_localization_text(p)
        except Exception:
            continue
        m = re.search(r'^\s*name\s*=\s*["\']([^"\']+)["\']', text, flags=re.I | re.M)
        if m:
            return m.group(1).strip()
    # Victoria 3 Workshop Mods use the newer .metadata/metadata.json layout
    # instead of descriptor.mod.  Keep the legacy Paradox descriptors first so
    # existing CK3/HOI4/Stellaris/EU Mods retain their current display names.
    metadata = mod_root / ".metadata" / "metadata.json"
    if metadata.is_file():
        try:
            text = metadata.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            pass
        else:
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                payload = None
            name = payload.get("name") if isinstance(payload, dict) else None
            if not isinstance(name, str) or not name.strip():
                # Some published Vic3 Mods contain an unescaped Windows path,
                # making the document invalid JSON even though the name field is
                # intact.  Recover only that quoted scalar; never interpret the
                # rest of a malformed metadata document.
                match = re.search(r'^\s*"name"\s*:\s*"((?:\\.|[^"\\])*)"', text, flags=re.I | re.M)
                if match:
                    try:
                        name = json.loads(f'"{match.group(1)}"')
                    except json.JSONDecodeError:
                        name = match.group(1)
            if isinstance(name, str) and name.strip():
                return name.strip()
    return mod_root.name or str(mod_root)


# CK3・Victoria 3・EU5 は "localization"、HOI4・Stellaris・EU4 は "localisation"。
LOCALIZATION_DIR_NAMES = ("localization", "localisation")
# localisation を使うゲーム（Steam の appid と書類フォルダ名）。
_LOCALISATION_GAME_MARKERS = (
    "/workshop/content/394360/", "/workshop/content/281990/", "/workshop/content/236850/",
    "/hearts of iron iv/", "/stellaris/", "/europa universalis iv/",
)


def is_localization_dir_name(name: str) -> bool:
    """localization / localisation のどちらの綴りでも True。"""
    return str(name).lower() in LOCALIZATION_DIR_NAMES


def _existing_localization_dir(mod_root: Path) -> Optional[Path]:
    for name in LOCALIZATION_DIR_NAMES:
        loc = mod_root / name
        if loc.is_dir():
            return loc
    return None


def localization_dir_path(mod_root: Path) -> Path:
    """Mod の localization フォルダの場所を返す（まだ無ければ、作るべき場所）。

    既にあればその綴りを使い、無ければ Mod の置き場所から判断したゲームの綴りにする。
    """
    mod_root = Path(mod_root)
    if is_localization_dir_name(mod_root.name):
        return mod_root
    existing = _existing_localization_dir(mod_root)
    if existing is not None:
        return existing
    normalized = (str(mod_root).replace("\\", "/").lower().rstrip("/")) + "/"
    if any(marker in normalized for marker in _LOCALISATION_GAME_MARKERS):
        return mod_root / "localisation"
    return mod_root / "localization"


def find_mod_roots(root: Path) -> List[Path]:
    """Find likely mod roots below *root* without crawling arbitrary deep trees.

    - If root itself is a localization directory, its parent is treated as one mod.
    - If root contains localization/, root itself is treated as one mod.
    - Otherwise immediate child directories containing localization/ are returned.
    - As a fallback, localization directories up to two levels below root are used.
    """
    root = Path(root)
    if _in_restore_stage(root) or not root.exists():
        return []
    if root.is_file():
        return []
    if is_localization_dir_name(root.name):
        return [root.parent]
    if _existing_localization_dir(root) is not None:
        return [root]

    found: List[Path] = []
    try:
        for child in sorted(p for p in root.iterdir() if p.is_dir()):
            if not _is_restore_stage(child) and _existing_localization_dir(child) is not None:
                found.append(child)
    except OSError:
        pass
    if found:
        return found

    # Fallback for layouts such as <root>/<category>/<mod>/localization.
    seen = set()
    try:
        locs = [loc for name in LOCALIZATION_DIR_NAMES for loc in root.glob(f"*/*/{name}")]
        for loc in locs:
            if not _in_restore_stage(loc) and loc.is_dir():
                mod = loc.parent
                key = str(mod.resolve())
                if key not in seen:
                    seen.add(key); found.append(mod)
    except OSError:
        pass
    return sorted(found)


def mod_localization_root(mod_root: Path) -> Optional[Path]:
    mod_root = Path(mod_root)
    if is_localization_dir_name(mod_root.name) and mod_root.is_dir():
        return mod_root
    return _existing_localization_dir(mod_root)



def _relation_source_languages(data: dict, *, target_lang: str = "japanese") -> dict:
    if target_lang == "japanese":
        return {"english": data.get("english") or {}, "simp_chinese": data.get("simp_chinese") or {}}
    languages = data.get("languages") or {}
    order = ["english", "simp_chinese", *sorted(set(languages) - {"english", "simp_chinese"})]
    return {language: languages[language] for language in order
            if language != target_lang and languages.get(language)}


def _relation_source_view(languages: dict, preferred_source: str = "english",
                          *, target_lang: str = "japanese") -> Tuple[dict, dict]:
    order = ["english", "simp_chinese", *sorted(set(languages) - {"english", "simp_chinese"})]
    if preferred_source != target_lang and languages.get(preferred_source):
        order = [preferred_source, *[language for language in order if language != preferred_source]]
    entries, language_by_key = {}, {}
    for language in order:
        if language == target_lang:
            continue
        for key, value in (languages.get(language) or {}).items():
            if key not in entries:
                entries[key] = value
                language_by_key[key] = language
    return entries, language_by_key


def _collect_mod_language_entries(mod_root: Path, *, target_lang: str = "japanese") -> dict:
    """Collect languages; historical Japanese field names alias the requested target."""
    loc = mod_localization_root(mod_root)
    result = {"localization": str(loc) if loc else "", "source": {}, "english": {},
              "simp_chinese": {}, "japanese": {}, "japanese_files": [], "languages": {},
              "language_files": {}}
    if target_lang != "japanese":
        result["language_paths"] = {}
    if not loc:
        return result
    for f in gather_yml_files(loc):
        try:
            lang, entries, _ = parse_localization_file(f)
        except Exception:
            continue
        if lang:
            result["languages"].setdefault(lang, {}).update(entries)
            result["language_files"][lang] = int(result["language_files"].get(lang, 0)) + 1
            if target_lang != "japanese":
                result["language_paths"].setdefault(lang, {}).update({key: str(f) for key in entries})
        if lang == target_lang:
            result["japanese"].update(entries)
            result["japanese_files"].append(str(f))
        elif lang == "english":
            result["english"].update(entries)
        elif lang == "simp_chinese":
            result["simp_chinese"].update(entries)
    result["source"].update(result["english"])
    for k, v in result["simp_chinese"].items():
        result["source"].setdefault(k, v)
    if target_lang != "japanese":
        result["source"], _ = _relation_source_view(result["languages"], target_lang=target_lang)
    return result


def _descriptor_dependency_names(mod_root: Path) -> List[str]:
    """Return descriptor dependency names declared by a Paradox mod.

    Paradox descriptors normally store dependencies as a quoted-string block.  The
    parser is deliberately conservative: malformed descriptors simply contribute no
    dependency evidence instead of failing Mod discovery.
    """
    root = Path(mod_root)
    files: List[Path] = []
    descriptor = root / "descriptor.mod"
    if descriptor.is_file():
        files.append(descriptor)
    try:
        files.extend([x for x in sorted(root.glob("*.mod"))[:5] if x not in files])
    except OSError:
        pass
    names: List[str] = []
    seen = set()
    for fp in files:
        try:
            text = read_localization_text(fp)
        except Exception:
            continue
        for m in re.finditer(r'\bdependencies\s*=\s*\{(.*?)\}', text, flags=re.I | re.S):
            block = m.group(1)
            for q in re.findall(r'["\']([^"\']+)["\']', block):
                value = q.strip()
                if value and value.lower() not in seen:
                    seen.add(value.lower()); names.append(value)
    return names


def _descriptor_tag_names(mod_root: Path) -> List[str]:
    """Return descriptor tags without treating descriptor text as instructions."""
    root = Path(mod_root)
    files = [root / "descriptor.mod"]
    try:
        files.extend(sorted(root.glob("*.mod"))[:5])
    except OSError:
        pass
    tags = []
    seen = set()
    for fp in files:
        if not fp.is_file():
            continue
        try:
            text = read_localization_text(fp)
        except Exception:
            continue
        for match in re.finditer(r'\btags\s*=\s*\{(.*?)\}', text, flags=re.I | re.S):
            for raw in re.findall(r'["\']([^"\']+)["\']', match.group(1)):
                value = raw.strip()
                if value and value.casefold() not in seen:
                    seen.add(value.casefold())
                    tags.append(value)
    return tags


def translation_localization_format_profile(mod_root: Path, english_entries: Optional[dict] = None) -> dict:
    """Detect legacy Japanese-in-l_english translation layouts conservatively."""
    root = Path(mod_root)
    name = detect_mod_name(root)
    tags = _descriptor_tag_names(root)
    hint_text = " ".join([name, *tags]).casefold()
    translation_hint = bool(re.search(
        r'japanese|translation|locali[sz]ation|日本語|(?:^|[^a-z0-9])\+?jp(?:[^a-z0-9]|$)',
        hint_text,
    ))
    if english_entries is None:
        english_entries = (_collect_mod_language_entries(root).get("english") or {})
    english_entries = dict(english_entries or {})
    kana_keys = sum(
        1 for value in english_entries.values()
        if re.search(r'[\u3041-\u3096\u30a1-\u30faー]', str(value or ""))
    )
    english_count = len(english_entries)
    kana_rate = kana_keys / max(1, english_count)
    legacy_layout = bool(
        (translation_hint and kana_keys >= 5 and kana_rate >= 0.20)
        or (kana_keys >= 50 and kana_rate >= 0.50)
    )
    return {
        "translation_hint": translation_hint,
        "descriptor_tags": tags,
        "english_key_count": english_count,
        "english_japanese_text_keys": kana_keys,
        "english_japanese_text_rate": kana_rate,
        "legacy_english_japanese_layout": legacy_layout,
    }


def translation_localization_warnings(profile: dict, *, japanese_files: int,
                                      has_review_candidate: bool,
                                      has_external_translation: bool) -> List[str]:
    warnings = []
    if profile.get("legacy_english_japanese_layout"):
        warnings.append(
            i18n.t('u9.legacy_translation_warning')
        )
    if (profile.get("translation_hint")
            and (profile.get("legacy_english_japanese_layout") or japanese_files > 0)
            and has_review_candidate
            and not has_external_translation):
        warnings.append(
            i18n.t('u9.translation_source_unknown')
        )
    return warnings


def apply_translation_warning_status(result: dict) -> dict:
    """Keep format warnings visible after later status/message refinement."""
    warnings = list(result.get("translation_warnings") or [])
    if not warnings:
        return result
    profile = dict(result.get("translation_format_profile") or {})
    result["status"] = (
        "要確認（旧式日本語化）"
        if profile.get("legacy_english_japanese_layout")
        else "要確認（関連元未特定）"
    )
    warning_ids = result.get("translation_warning_ids") or []
    warning_part = (ui_status.message_part("u9.warnings_" + "_".join(warning_ids))
                    if warning_ids else ui_status.message_part("u9.warning_text", warnings=" ".join(warnings)))
    warning_text = ui_status.build_message([warning_part])
    if result.get("message_parts"):
        if warning_part not in result["message_parts"]:
            result["message_parts"].append(warning_part)
        result["message"] = ui_status.build_message(result["message_parts"])
    else:
        message = str(result.get("message") or "")
        if warning_text not in message:
            result["message"] = (message + " " + warning_text).strip()
    return result


def _mod_content_profile(mod_root: Path, japanese_files: int = 0,
                         english_files: int = 0, chinese_files: int = 0,
                         other_language_files: int = 0) -> dict:
    """Describe whether a Mod is localization-centric without leaving its root.

    This is supplementary evidence only.  Translation Mods can legitimately bundle
    fonts/GUI/compatibility files, so non-localization content reduces the score but
    never hard-rejects a candidate.
    """
    root = Path(mod_root)
    gameplay_dirs = {
        "common", "events", "history", "decisions", "activities", "missions",
        "map_data", "map", "gfx", "gui", "music", "sound", "tutorial",
    }
    present_gameplay_dirs = []
    gameplay_files = 0
    other_files = 0
    try:
        children = list(root.iterdir())
    except OSError:
        children = []
    for child in children:
        name = child.name.lower()
        if name in {*LOCALIZATION_DIR_NAMES, ".git", ".github", "__pycache__"}:
            continue
        if child.is_file():
            if name in {"descriptor.mod", "thumbnail.png"} or name.endswith(".mod"):
                continue
            other_files += 1
            continue
        if not child.is_dir():
            continue
        # A nested independent Mod is a hard boundary for profiling.
        if (child / "descriptor.mod").exists() and _existing_localization_dir(child) is not None:
            continue
        count = 0
        try:
            for _, dirs, files in os.walk(child):
                # Do not descend into nested independent Mods.
                dirs[:] = [d for d in dirs if d not in {".git", "__pycache__"}]
                count += len(files)
                if count > 5000:
                    break
        except OSError:
            count = 0
        if name in gameplay_dirs:
            if count:
                present_gameplay_dirs.append(name)
            gameplay_files += count
        else:
            other_files += count
    localization_files = (int(japanese_files or 0) + int(english_files or 0) +
                          int(chinese_files or 0) + int(other_language_files or 0))
    non_localization_files = gameplay_files + other_files
    total_relevant = localization_files + non_localization_files
    localization_ratio = localization_files / max(1, total_relevant)
    return {
        "localization_files": localization_files,
        "non_localization_files": non_localization_files,
        "gameplay_files": gameplay_files,
        "other_files": other_files,
        "gameplay_dirs": sorted(set(present_gameplay_dirs)),
        "localization_ratio": localization_ratio,
    }


def build_translation_mod_index(mod_roots: Iterable[Path], *, target_lang: str = "japanese") -> List[dict]:
    """Build a reusable index of Japanese-localization candidate Mods.

    Each candidate carries structural and descriptor evidence used by the weighted
    v0.11.33 relationship classifier.  The first-seen role gate is applied by the UI
    before roots reach this function.
    """
    if target_lang == "english":
        return []
    rows = []
    for root in mod_roots:
        root = Path(root)
        if game_language_warning(target_lang, root):
            continue
        data = _collect_mod_language_entries(root, target_lang=target_lang)
        ja = data.get("japanese", {})
        if not ja:
            continue
        jp_files = len(data.get("japanese_files") or [])
        # Count localization files by language and keep every language's exact key set.
        language_files = dict(data.get("language_files") or {})
        en_files = int(language_files.get("english", 0) or 0) if target_lang != "english" else 0
        zh_files = int(language_files.get("simp_chinese", 0) or 0) if target_lang != "simp_chinese" else 0
        other_language_files = sum(int(v or 0) for k, v in language_files.items()
                                   if k not in {target_lang, "english", "simp_chinese"})
        language_keys = {lang: set(entries or {}) for lang, entries in (data.get("languages") or {}).items()}
        loc_root = Path(data.get("localization") or localization_dir_path(root))
        localization_folder_names = []
        seen_folder_names = set()
        for raw_file in data.get("japanese_files") or []:
            try:
                rel_parent = Path(raw_file).parent.relative_to(loc_root)
                parts = list(rel_parent.parts)
            except Exception:
                parts = list(Path(raw_file).parent.parts)
            for part in parts:
                low = part.lower()
                if low in {*LOCALIZATION_DIR_NAMES, target_lang} or (target_lang == "japanese" and low == "ja"):
                    continue
                if part and low not in seen_folder_names:
                    seen_folder_names.add(low)
                    localization_folder_names.append(part)
        rows.append({
            "target_lang": target_lang,
            "path": str(root),
            "mod": detect_mod_name(root),
            "localization": data.get("localization", ""),
            "japanese": ja,
            "japanese_keys": set(ja),
            "japanese_files": jp_files,
            "japanese_file_paths": list(data.get("japanese_files") or []),
            "localization_folder_names": localization_folder_names,
            "english_files": en_files,
            "chinese_files": zh_files,
            "other_language_files": other_language_files,
            "language_files": language_files,
            "language_keys": language_keys,
            "source_language_entries": _relation_source_languages(data, target_lang=target_lang),
            "dependencies": _descriptor_dependency_names(root),
            "profile": _mod_content_profile(root, jp_files, en_files, zh_files, other_language_files),
        })
        if target_lang != "japanese":
            rows[-1]["language_paths"] = data.get("language_paths") or {}
    return rows


def _normalize_mod_name_for_match(name: str, *, target_lang: str = "japanese") -> str:
    text = (name or "").lower()
    tokens = ["translation", "localization", "localisation", target_lang]
    if target_lang == "japanese":
        tokens = ["japanese", "日本語化", "日本語", "translation", "localization", "localisation", "jp", "ja"]
    for token in tokens:
        text = text.replace(token, " ")
    if target_lang == "japanese":
        return re.sub(r'[^0-9a-z\u3040-\u30ff\u4e00-\u9fff]+', '', text)
    return re.sub(r'[^\w]+', '', text, flags=re.UNICODE)


def _normalize_localization_folder_for_match(name: str, *, target_lang: str = "japanese") -> str:
    """Normalize a localization subfolder for supplementary Mod-name evidence."""
    text = (name or "").strip().lower()
    # Comprehensive translation packs commonly keep an explicit empty marker to
    # remember supported Mods even when the current translation payload is empty.
    text = re.sub(r'(?i)(?:[\s_\-\.]+)(?:empty|emptied|no[_\- ]?translation)$', '', text)
    return _normalize_mod_name_for_match(text, target_lang=target_lang)


def _localization_folder_name_evidence(source_name: str, row: dict, *, target_lang: str = "japanese") -> dict:
    """Return additive evidence when Japanese localization folders name the source Mod.

    This is intentionally supplementary only: the source-side exact-key gate remains
    mandatory, so a folder-name coincidence can improve ranking but cannot establish a
    relationship by itself.
    """
    source_norm = _normalize_mod_name_for_match(source_name, target_lang=target_lang)
    if not source_norm:
        return {"points": 0.0, "matched_folder": "", "match_type": "none"}
    best = {"points": 0.0, "matched_folder": "", "match_type": "none"}
    for folder in row.get("localization_folder_names") or []:
        folder_norm = _normalize_localization_folder_for_match(str(folder), target_lang=target_lang)
        if not folder_norm:
            continue
        if folder_norm == source_norm:
            return {"points": 15.0, "matched_folder": str(folder), "match_type": "exact"}
        # Allow a conservative contained-name bonus for pack layouts such as
        # "Battle Graphics compatibility" while avoiding tiny/common-name matches.
        if len(source_norm) >= 6 and len(folder_norm) >= 6 and (source_norm in folder_norm or folder_norm in source_norm):
            if best["points"] < 8.0:
                best = {"points": 8.0, "matched_folder": str(folder), "match_type": "contains"}
    return best


def _external_gap_candidates(source_entries: Dict[str, str], japanese_entries: Dict[str, str],
                             english_entries: Optional[Dict[str, str]] = None,
                             chinese_entries: Optional[Dict[str, str]] = None, *, target_lang: str = "japanese",
                             source_language_by_key: Optional[dict] = None) -> List[dict]:
    """Return real translation gaps for an external Japanese translation mod."""
    english_entries = english_entries or {}
    chinese_entries = chinese_entries or {}
    if target_lang == "english":
        english_entries = {}
    if target_lang == "simp_chinese":
        chinese_entries = {}
    candidates = []
    for key, source_text in source_entries.items():
        if (source_language_by_key or {}).get(key) == target_lang:
            continue
        in_en = key in english_entries
        in_zh = key in chinese_entries
        origin = "shared" if in_en and in_zh else "english_only" if in_en else "chinese_only" if in_zh else "other"
        source_lang = "english" if in_en else "simp_chinese" if in_zh else "english"
        source_lang = (source_language_by_key or {}).get(key, source_lang)
        if source_lang == target_lang:
            continue
        if target_lang == "english" and in_zh:
            source_text = chinese_entries[key]
        elif target_lang == "simp_chinese" and in_en:
            source_text = english_entries[key]
        if looks_untranslatable(source_text):
            continue
        target = japanese_entries.get(key)
        if target is None:
            candidates.append({"kind": "missing_key", "key": key, "source_text": source_text,
                               "target_text": "", "confidence": "確定", "source_origin": origin,
                               "source_lang": source_lang, "needs_llm": False})
            continue
        if (looks_untranslated(source_text, target, source_lang, target_lang=target_lang)
                or (target_lang != "japanese" and _qa_same_as_source_candidate(
                    key, source_text, target, source_lang, target_lang, None))):
            candidates.append({"kind": "source_copy", "key": key, "source_text": source_text,
                               "target_text": target, "confidence": "確定", "source_origin": origin,
                               "source_lang": source_lang, "needs_llm": False})
            continue
        if looks_foreign_in_target(target, target_lang):
            candidates.append({"kind": "foreign_text", "key": key, "source_text": source_text,
                               "target_text": target, "confidence": "要確認", "source_origin": origin,
                               "source_lang": source_lang, "needs_llm": True})
    return candidates


def _translation_mod_weight_legacy(source_name: str, source_keys: set, row: dict, *, target_lang: str = "japanese") -> dict:
    """Score one Japanese Mod candidate using two-stage exact-key evidence.

    v0.11.51 uses a fixed evidence threshold for ordinary/large Mods:
    * source has 100+ exact localization keys -> at least 50 exact keys must match
    * source has fewer than 100 keys -> >=20% remains sufficient so small Mods and
      recently-added localization fragments are not rejected too aggressively.

    A pure Japanese-localization package receives substantially stronger structural
    evidence.  For such packages, a strong candidate-side match can serve as an
    alternate relationship gate so partial translation Mods are not rejected merely
    because the source Mod itself is very large.

    Other localization languages are evaluated separately.  Their mere existence is
    not a penalty: only poor exact-key relationship with the same source Mod reduces
    the score.  Manual relation overrides are still applied by the caller afterwards.
    """
    source_keys = set(source_keys or set())
    ja_keys = set(row.get("japanese_keys") or set(row.get("japanese", {}) or {}))
    overlap = source_keys & ja_keys
    overlap_n = len(overlap)
    source_count = len(source_keys)
    coverage = overlap_n / max(1, source_count)
    precision = overlap_n / max(1, len(ja_keys))
    profile = dict(row.get("profile") or {})
    dependencies = list(row.get("dependencies") or [])
    source_norm = _normalize_mod_name_for_match(source_name, target_lang=target_lang)

    # Relationship gate.  Large Mods use a fixed 50-key requirement rather than
    # demanding 50% of the whole source Mod.  This keeps a 10,000-key Mod from
    # requiring 5,000 translated keys merely to prove a relationship.
    if source_count >= 100:
        required_match_count = 50
        required_coverage = min(1.0, required_match_count / max(1, source_count))
        ordinary_gate = overlap_n >= required_match_count
    else:
        required_match_count = max(1, int((source_count * 0.20) + 0.999999))
        required_coverage = 0.20
        ordinary_gate = coverage >= required_coverage
    # Reaching the exact-key gate must provide meaningful positive evidence even for
    # small Mods.  Large Mods scale toward 45 points once 50 exact keys are reached.
    if ordinary_gate:
        if source_count >= 100:
            key_points = min(45.0, max(15.0, 15.0 + (overlap_n - 50) * 0.30))
        else:
            key_points = max(15.0, coverage * 45.0)
    else:
        key_points = 0.0

    # Weighted structural evidence for a translation-only Mod. descriptor.mod,
    # thumbnail and readme files are ignored by the profiler.  v0.11.46 makes a
    # *pure Japanese-localization package* the strongest possible structural signal.
    # Other localization languages are not rejected here; their relationship is
    # evaluated independently below and only unrelated payload is penalized.
    loc_ratio = float(profile.get("localization_ratio", 0.0) or 0.0)
    non_loc = int(profile.get("non_localization_files", 0) or 0)
    gameplay_files = int(profile.get("gameplay_files", 0) or 0)
    gameplay_dirs = list(profile.get("gameplay_dirs") or [])
    other_files = int(profile.get("other_files", 0) or 0)
    language_files = dict(row.get("language_files") or {})
    japanese_file_count = int(language_files.get(target_lang, row.get("japanese_files", 0)) or 0)
    non_japanese_loc_files = sum(
        int(v or 0) for lang, v in language_files.items() if lang != target_lang
    )
    pure_japanese_localization = bool(
        japanese_file_count > 0 and non_japanese_loc_files == 0 and non_loc == 0
    )
    if pure_japanese_localization:
        # v0.11.51: Japanese-only localization packages are much stronger evidence
        # than ordinary localization-heavy Mods.  This intentionally separates a
        # dedicated translation package from a gameplay Mod that merely ships JP text.
        translation_only_points = 60.0
        structure_label = i18n.t('u9.structure_japanese_only.target', target_name=i18n.t("lang." + target_lang))
    elif non_loc == 0:
        translation_only_points = 30.0
        structure_label = i18n.t('u9.structure_localization_only')
    elif gameplay_files == 0 and other_files <= 3:
        translation_only_points = 27.5
        structure_label = i18n.t('u9.structure_helper_only.target', target_name=i18n.t("lang." + target_lang))
    elif gameplay_files == 0 and loc_ratio >= 0.80:
        translation_only_points = 22.5
        structure_label = i18n.t('u9.structure_localization_focused')
    elif loc_ratio >= 0.60:
        translation_only_points = 15.0
        structure_label = i18n.t('u9.structure_localization_dominant')
    elif loc_ratio >= 0.30:
        translation_only_points = 7.5
        structure_label = i18n.t('u9.structure_mixed')
    else:
        translation_only_points = 0.0
        structure_label = i18n.t('u9.structure_gameplay')

    dependency_match = False
    matched_dependency = ""
    for dep in dependencies:
        dep_norm = _normalize_mod_name_for_match(dep, target_lang=target_lang)
        if source_norm and dep_norm and (source_norm == dep_norm or source_norm in dep_norm or dep_norm in source_norm):
            dependency_match = True; matched_dependency = dep; break
    dependency_points = 20.0 if dependency_match else 0.0

    if gameplay_files <= 0:
        low_gameplay_points = 10.0
    elif gameplay_files <= 5:
        low_gameplay_points = 5.0
    elif gameplay_files <= 25:
        low_gameplay_points = 2.5
    else:
        low_gameplay_points = 0.0

    # Evaluate every non-Japanese localization language against the same source Mod.
    # A language that covers the source well is evidence-neutral; unrelated language
    # payload reduces confidence.  This replaces the old file-count-only penalty.
    language_keys = dict(row.get("language_keys") or {})
    language_files = dict(row.get("language_files") or {})
    other_language_relations = []
    for lang, keys in sorted(language_keys.items()):
        if lang == target_lang:
            continue
        keys = set(keys or set())
        if not keys:
            continue
        lang_overlap = len(source_keys & keys)
        source_relation = lang_overlap / max(1, source_count)
        candidate_precision = lang_overlap / max(1, len(keys))
        relation_quality = min(1.0, source_relation / max(required_coverage, 1e-9))
        other_language_relations.append({
            "language": lang,
            "coverage": source_relation,
            "quality": relation_quality,
            "precision": candidate_precision,
            "overlap_keys": lang_overlap,
            "keys": len(keys),
            "files": int(language_files.get(lang, 0) or 0),
        })
    if other_language_relations:
        # Average source-side relationship across languages.  Each language gets one
        # vote so a giant unrelated localization cannot dominate merely by file count.
        avg_other_relation = sum(x["coverage"] for x in other_language_relations) / len(other_language_relations)
        avg_other_quality = sum(x["quality"] for x in other_language_relations) / len(other_language_relations)
        other_language_penalty = -20.0 * max(0.0, 1.0 - avg_other_quality)
    else:
        avg_other_relation = 1.0
        avg_other_quality = 1.0
        other_language_penalty = 0.0

    folder_evidence = _localization_folder_name_evidence(source_name, row, target_lang=target_lang)
    localization_folder_points = float(folder_evidence.get("points", 0.0) or 0.0)

    # v0.11.57: protect against mistaking a base-game Japanese correction Mod for
    # a dedicated translation Mod.  The direction of this ratio is intentional:
    # the denominator is the Japanese candidate's own key set, never the source Mod
    # or the base game's much larger key set.  If 70%+ of the candidate's Japanese
    # keys already exist in the base game, it is likely correcting/replacing vanilla
    # Japanese localization.  Apply a strong *penalty* rather than a hard rejection so
    # explicit/manual relationships and unusually strong dedicated evidence can still
    # win when appropriate.
    base_game_keys = set(row.get("base_game_keys") or set())
    base_game_match_n = len(ja_keys & base_game_keys) if base_game_keys else 0
    base_game_match_ratio = base_game_match_n / max(1, len(ja_keys)) if base_game_keys else 0.0
    base_game_penalty = 0.0
    if base_game_keys and base_game_match_ratio >= 0.70:
        # This is an exception-level penalty rather than a hard rejection.  -100
        # guarantees that ordinary automatic evidence cannot turn a base-language
        # correction package into another Mod's trusted translation, while an
        # explicit manual relation can still override the automatic score later.
        base_game_penalty = -100.0

    # Alternate gate for partial translation Mods.  Pure Japanese localization plus
    # a strong candidate-side match is sufficiently specific to establish a relation
    # even when fewer than 50 keys exist in the translation package.  Requiring at
    # least 10 exact keys prevents one or two generic keys from producing false links.
    pure_japanese_relation_gate = bool(
        pure_japanese_localization and overlap_n >= 10 and precision >= 0.50
    )
    gate = ordinary_gate or pure_japanese_relation_gate

    raw_score = (key_points + translation_only_points + dependency_points +
                 low_gameplay_points + localization_folder_points + other_language_penalty +
                 base_game_penalty)
    score = max(0.0, min(100.0, raw_score))
    if not gate:
        classification = "rejected"
    elif score >= 60.0:
        classification = "auto"
    elif score >= 40.0:
        classification = "candidate"
    else:
        classification = "rejected"

    threshold_label = i18n.t('u9.legacy_threshold_large') if source_count >= 100 else i18n.t('u9.legacy_threshold_small')
    reasons = [
        i18n.t('u9.legacy_source_coverage', percent=coverage*100, matched=overlap_n, total=source_count, threshold=threshold_label, points=key_points),
        i18n.t('u9.legacy_candidate_coverage.target', percent=precision*100, matched=overlap_n, total=len(ja_keys), target_name=i18n.t("lang." + target_lang)),
        i18n.t('u9.legacy_structure_score.target', kind=structure_label, japanese_file_count=japanese_file_count, other_language_file_count=non_japanese_loc_files, localization_percent=loc_ratio*100, non_localization_file_count=non_loc, points=translation_only_points, target_name=i18n.t("lang." + target_lang)),
        (i18n.t('u9.legacy_folder_match', folder_name=folder_evidence.get('matched_folder'), points=localization_folder_points)
         if localization_folder_points > 0 else i18n.t('u9.legacy_no_folder_match')),
        (i18n.t('u9.legacy_dependency_match', dependency=matched_dependency) if dependency_match else i18n.t('u9.legacy_no_dependency')),
        i18n.t('u9.legacy_gameplay_score', file_count=gameplay_files, category_count=len(gameplay_dirs), points=low_gameplay_points),
    ]
    if other_language_relations:
        details = ", ".join(
            f"{x['language']} {x['coverage']*100:.1f}% ({x['overlap_keys']}/{source_count})"
            for x in other_language_relations
        )
        reasons.append(i18n.t('u9.legacy_other_language_score', details=details, average_quality_percent=avg_other_quality*100, points=other_language_penalty))
    else:
        reasons.append(i18n.t('u9.legacy_no_other_language'))
    if base_game_keys:
        if base_game_match_ratio >= 0.70:
            reasons.append(
                i18n.t('u9.legacy_base_penalty.target', percent=base_game_match_ratio*100, matched=base_game_match_n, total=len(ja_keys), points=base_game_penalty, target_name=i18n.t("lang." + target_lang))
            )
        else:
            reasons.append(
                i18n.t('u9.legacy_base_no_penalty.target', percent=base_game_match_ratio*100, matched=base_game_match_n, total=len(ja_keys), target_name=i18n.t("lang." + target_lang))
            )
    else:
        reasons.append(i18n.t('u9.legacy_base_unavailable' if target_lang == 'japanese' else 'u9.legacy_base_unavailable.language', target_name=i18n.t('lang.' + target_lang)))
    if pure_japanese_relation_gate and not ordinary_gate:
        reasons.append(
            i18n.t('u9.legacy_exception_gate.target', percent=precision*100, matched=overlap_n, target_name=i18n.t("lang." + target_lang))
        )
    if not gate:
        if source_count >= 100:
            reasons.append(i18n.t('u9.legacy_few_matches'))
        else:
            reasons.append(i18n.t('u9.legacy_low_coverage', threshold_percent=required_coverage*100))
    return {
        "score": score, "raw_score": raw_score, "classification": classification,
        "precision": precision, "coverage": coverage, "source_match_ratio": coverage, "overlap_keys": overlap_n,
        "source_keys": source_count, "japanese_keys": len(ja_keys), "required_coverage": required_coverage,
        "required_match_count": required_match_count, "ordinary_gate": ordinary_gate,
        "pure_japanese_relation_gate": pure_japanese_relation_gate,
        "key_points": key_points, "translation_only_points": translation_only_points,
        "dependency_points": dependency_points, "low_gameplay_points": low_gameplay_points,
        "localization_folder_points": localization_folder_points,
        "localization_folder_match": folder_evidence.get("matched_folder", ""),
        "localization_folder_match_type": folder_evidence.get("match_type", "none"),
        "source_language_penalty": other_language_penalty,
        "other_language_penalty": other_language_penalty,
        "base_game_match_ratio": base_game_match_ratio,
        "base_game_match_keys": base_game_match_n,
        "base_game_key_count": len(base_game_keys),
        "base_game_penalty": base_game_penalty,
        "other_language_relation": avg_other_relation,
        "other_language_quality": avg_other_quality,
        "other_language_relations": other_language_relations,
        "dependency_match": dependency_match, "matched_dependency": matched_dependency,
        "profile": profile, "structure_label": structure_label,
        "japanese_localization_files": japanese_file_count,
        "non_japanese_localization_files": non_japanese_loc_files,
        "reasons": reasons,
    }


def _normalized_relation_text(value: str) -> str:
    """Normalize non-semantic whitespace before exact source-text comparison."""
    return re.sub(r"\s+", " ", str(value or "").strip())


def classify_translation_candidate_role(row: dict, *, target_lang: str = "japanese", source_language_entries: Optional[dict] = None, source_language_paths: Optional[dict] = None) -> dict:
    """Classify candidate shape independently from any one source Mod relation."""
    japanese_keys = set(row.get("japanese_keys") or set(row.get("japanese", {}) or {}))
    language_keys = dict(row.get("language_keys") or {})
    source_entries = dict(row.get("source_language_entries") or {})
    english_keys = set(language_keys.get("english") or set(source_entries.get("english", {}) or {}))
    chinese_keys = set(language_keys.get("simp_chinese") or set(source_entries.get("simp_chinese", {}) or {}))
    paired_keys = japanese_keys & (english_keys | chinese_keys)
    if target_lang != "japanese":
        paired_keys = japanese_keys & set().union(*[
            set(keys) for language, keys in language_keys.items() if language != target_lang], *[
            set(entries) for language, entries in source_entries.items() if language != target_lang])
    base_game_keys = set(row.get("base_game_keys") or set())
    japanese_count = len(japanese_keys)
    base_count = len(japanese_keys & base_game_keys)
    non_base_count = max(0, japanese_count - base_count)
    base_rate = base_count / max(1, japanese_count)
    non_base_rate = non_base_count / max(1, japanese_count)
    paired_rate = len(paired_keys) / max(1, japanese_count)

    if paired_rate >= 0.80:
        localization_shape = "self_localized"
    elif paired_rate <= 0.20:
        localization_shape = "translation_only"
    else:
        localization_shape = "mixed"

    base_dominant = bool(japanese_count and base_rate >= 0.70)
    base_translation = bool(japanese_count >= 50 and base_rate >= 0.80)
    small_base_candidate = bool(0 < japanese_count < 50 and base_rate >= 0.80)
    if base_translation:
        base_classification = "base_translation"
    elif small_base_candidate:
        base_classification = "small_base_candidate"
    elif base_dominant:
        base_classification = "large_override_candidate"
    else:
        base_classification = "normal"
    copy_evidence = {}
    if target_lang not in {"japanese", "english"}:
        originals = source_language_entries if source_language_entries is not None else source_entries
        original_paths = source_language_paths if source_language_paths is not None else (row.get("language_paths") or {})
        english = originals.get("english") or {}
        chinese = originals.get("simp_chinese") or {}
        comparable = identical = 0
        for key, target in (row.get("japanese") or {}).items():
            source_lang = "english" if key in english else "simp_chinese"
            source = english.get(key) if key in english else chinese.get(key)
            source_file = Path((original_paths.get(source_lang) or {}).get(key) or row.get("path") or "")
            if source is None or not _qa_same_as_source_candidate(key, source, source, source_lang, target_lang, source_file):
                continue
            comparable += 1
            identical += int(_qa_same_as_source_candidate(key, source, target, source_lang, target_lang, source_file))
        copy_evidence = {"candidate_source_comparable": comparable, "candidate_source_identical": identical}
        if comparable >= 20 and identical / comparable >= 0.80:
            copy_evidence["candidate_rejected"] = "source_copy"
    return {
        **copy_evidence,
        "candidate_total_keys": japanese_count,
        "candidate_base_keys": base_count,
        "candidate_base_rate": base_rate,
        "candidate_non_base_keys": non_base_count,
        "candidate_non_base_rate": non_base_rate,
        "candidate_paired_source_keys": len(paired_keys),
        "candidate_paired_source_rate": paired_rate,
        "candidate_localization_shape": localization_shape,
        "candidate_base_classification": base_classification,
        "candidate_base_dominant": base_dominant,
        "candidate_base_translation": base_translation,
        "candidate_small_base_candidate": small_base_candidate,
    }


def prepare_translation_source_profile(source_language_entries: dict,
                                       base_game_source_entries: Optional[dict] = None,
                                       base_game_keys: Optional[set] = None, *, target_lang: str = "japanese") -> dict:
    """Precompute source-side vanilla identity once for repeated candidate checks."""
    source_language_entries = source_language_entries or {}
    source_english = source_language_entries.get("english") or {}
    source_chinese = source_language_entries.get("simp_chinese") or {}
    if target_lang == "english":
        source_english = {}
    if target_lang == "simp_chinese":
        source_chinese = {}
    source_entries = dict(source_english)
    for key, value in source_chinese.items():
        source_entries.setdefault(key, value)
    source_keys = set(source_entries)
    if target_lang != "japanese":
        source_entries, _ = _relation_source_view(source_language_entries, target_lang=target_lang)
        source_keys = set(source_entries)

    base_entries = base_game_source_entries or {}
    base_english = base_entries.get("english") or {}
    base_chinese = base_entries.get("simp_chinese") or {}
    resolved_base_keys = set(base_game_keys or set()) | set(base_english) | set(base_chinese)

    unchanged_vanilla = set()
    changed_base = set()
    source_language_by_key = {}
    for key in source_keys:
        if key in source_english:
            source_language_by_key[key] = "english"
            if key in base_english:
                if _normalized_relation_text(source_english[key]) == _normalized_relation_text(base_english[key]):
                    unchanged_vanilla.add(key)
                else:
                    changed_base.add(key)
        elif key in source_chinese:
            source_language_by_key[key] = "simp_chinese"
            if key in base_chinese:
                if _normalized_relation_text(source_chinese[key]) == _normalized_relation_text(base_chinese[key]):
                    unchanged_vanilla.add(key)
                else:
                    changed_base.add(key)

    if target_lang != "japanese":
        source_entries, source_language_by_key = _relation_source_view(source_language_entries, target_lang=target_lang)
        resolved_base_keys = set(base_game_keys or set()) | set().union(*[
            set(entries) for language, entries in base_entries.items() if language != target_lang])
        unchanged_vanilla, changed_base = set(), set()
        for key, language in source_language_by_key.items():
            language_base = base_entries.get(language) or {}
            if key in language_base:
                if _normalized_relation_text(source_entries[key]) == _normalized_relation_text(language_base[key]):
                    unchanged_vanilla.add(key)
                else:
                    changed_base.add(key)
    return {
        "source_english": source_english,
        "source_chinese": source_chinese,
        "source_entries": source_entries,
        "source_keys": source_keys,
        "base_keys": resolved_base_keys,
        "unchanged_vanilla": unchanged_vanilla,
        "changed_base": changed_base,
        "source_language_by_key": source_language_by_key,
    }


class RelationKeyWeights(dict):
    """キー → 情報量。プールに無いキーの重み（default）を1回だけ計算して持つ。"""

    def __init__(self, values: Dict[str, float], default: float):
        super().__init__(values)
        self.default = default


def relation_key_weights(key_sets: Iterable[set]) -> "RelationKeyWeights":
    """キーごとの情報量（IDF）。w(k) = log((N + 1) / そのキーを持つ Mod の数)。

    多くの Mod に出てくるキー（国名など）ほど軽く、1つの Mod にしか無いキーほど重い。
    N+1 にしているのは、Mod が少ないとき（例：元Mod 1つと日本語化Modだけ）に重みが全部 0 になり、
    どの組も紐付かなくなるのを防ぐため。
    """
    sets = [set(x) for x in key_sets if x]
    n = len(sets)
    counts: Dict[str, int] = {}
    for keys in sets:
        for k in keys:
            counts[k] = counts.get(k, 0) + 1
    values = {k: math.log((n + 1) / c) for k, c in counts.items() if c}
    return RelationKeyWeights(values, math.log(n + 1) if n else 1.0)


def weighted_rate(part: set, whole: set, weights: Optional[Dict[str, float]]) -> float:
    """whole の重みの合計のうち part が占める割合。重みが無ければ件数の割合。"""
    if not whole:
        return 0.0
    if not weights:
        return len(part & whole) / len(whole)
    # プールに無いキーは「その Mod にしか無い」扱い（最も重い）
    default = getattr(weights, "default", None)
    if default is None:
        default = max(weights.values()) if weights else 1.0
    total = sum(weights.get(k, default) for k in whole)
    if total <= 0:
        return len(part & whole) / len(whole)
    return sum(weights.get(k, default) for k in (part & whole)) / total


def relation_overlap_specificity(overlap: set, weights: Optional[Dict[str, float]]) -> float:
    """共通キーの重みの平均 ÷ 最も重いキーの重み（0〜1）。重みが無ければ 1。"""
    if not weights or not overlap:
        return 1.0 if not weights else 0.0
    default = getattr(weights, "default", None) or max(weights.values())
    if default <= 0:
        return 1.0
    return min(1.0, sum(weights.get(k, default) for k in overlap) / (len(overlap) * default))


def relation_weighted_tier(source_rate: float, candidate_rate: float, overlap_keys: int = 0,
                           specificity: float = 1.0) -> str:
    if source_rate >= RELATION_AUTO_SOURCE_RATE or (
            source_rate >= RELATION_AUTO_PARTIAL_SOURCE_RATE and candidate_rate >= RELATION_AUTO_PARTIAL_CANDIDATE_RATE):
        return "auto"
    if (candidate_rate >= RELATION_PARTIAL_TRANSLATION_CANDIDATE_RATE
            and overlap_keys >= LARGE_RELATION_MIN_EFFECTIVE_KEYS
            and specificity >= RELATION_PARTIAL_MIN_SPECIFICITY):
        return "auto"  # 日本語化Modの中身のほとんどがこの元Modのもの（一部だけの日本語化）
    if source_rate >= RELATION_CANDIDATE_SOURCE_RATE:
        return "candidate"
    return "reject"


def translation_relation_evidence(source_language_entries: dict, row: dict,
                                  source_profile: Optional[dict] = None, *, target_lang: str = "japanese") -> dict:
    """Return source/candidate relation evidence after vanilla and text filtering."""
    if source_profile is None:
        source_profile = prepare_translation_source_profile(
            source_language_entries,
            row.get("base_game_source_entries") or {},
            set(row.get("base_game_keys") or set()),
            target_lang=target_lang,
        )
    source_english = source_profile.get("source_english") or {}
    source_chinese = source_profile.get("source_chinese") or {}
    source_keys = source_profile.get("source_keys") or set()
    base_keys = source_profile.get("base_keys") or set()
    unchanged_vanilla = source_profile.get("unchanged_vanilla") or set()
    changed_base = source_profile.get("changed_base") or set()
    source_language_by_key = source_profile.get("source_language_by_key") or {}

    japanese_keys = set(row.get("japanese_keys") or set(row.get("japanese", {}) or {}))
    candidate_source = row.get("source_language_entries") or {}
    candidate_english = candidate_source.get("english") or {}
    candidate_chinese = candidate_source.get("simp_chinese") or {}

    raw_overlap = source_keys & japanese_keys
    vanilla_overlap = raw_overlap & unchanged_vanilla
    changed_base_overlap = raw_overlap & changed_base
    non_base_overlap = {key for key in raw_overlap if key not in base_keys}
    preverified_overlap = raw_overlap - unchanged_vanilla
    effective_overlap = set()
    source_text_present = 0
    source_text_matches = 0
    source_text_mismatches = 0
    for key in preverified_overlap:
        language = source_language_by_key.get(key)
        if target_lang != "japanese" and key in (candidate_source.get(language) or {}):
            source_text_present += 1
            if _normalized_relation_text(source_profile["source_entries"][key]) == _normalized_relation_text(candidate_source[language][key]):
                source_text_matches += 1
                effective_overlap.add(key)
            else:
                source_text_mismatches += 1
        elif language == "english" and key in candidate_english:
            source_text_present += 1
            if _normalized_relation_text(source_english[key]) == _normalized_relation_text(candidate_english[key]):
                source_text_matches += 1
                effective_overlap.add(key)
            else:
                source_text_mismatches += 1
        elif language == "simp_chinese" and key in candidate_chinese:
            source_text_present += 1
            if _normalized_relation_text(source_chinese[key]) == _normalized_relation_text(candidate_chinese[key]):
                source_text_matches += 1
                effective_overlap.add(key)
            else:
                source_text_mismatches += 1
        else:
            effective_overlap.add(key)

    source_effective_keys = source_keys - unchanged_vanilla
    candidate_effective_keys = {
        key for key in japanese_keys
        if key not in base_keys or key in changed_base
    }
    source_rate = len(effective_overlap) / max(1, len(source_effective_keys))
    candidate_rate = len(effective_overlap) / max(1, len(candidate_effective_keys))
    key_weights = row.get("relation_key_weights") or {}
    if key_weights:
        # 元Mod側の重みの合計は、候補ごとに変わらないので元Modごとに1回だけ計算する。
        cache = source_profile.setdefault("_weight_sum_cache", {})
        cache_key = id(key_weights)
        if cache_key not in cache:
            default = getattr(key_weights, "default", None) or max(key_weights.values())
            cache[cache_key] = (sum(key_weights.get(k, default) for k in source_effective_keys), default)
        src_total, default = cache[cache_key]
        if src_total > 0:
            weighted_source_rate = sum(key_weights.get(k, default) for k in effective_overlap) / src_total
        else:
            weighted_source_rate = len(effective_overlap) / max(1, len(source_effective_keys))
    else:
        weighted_source_rate = weighted_rate(effective_overlap, source_effective_keys, key_weights)
    if key_weights:
        # 日本語化Mod側の重みの合計も、日本語化Modごとに1回だけ計算する。
        default = getattr(key_weights, "default", None) or max(key_weights.values())
        row_cache = row.setdefault("_relation_weight_cache", {})
        cand_key = (id(key_weights), len(candidate_effective_keys))
        if cand_key not in row_cache:
            row_cache[cand_key] = sum(key_weights.get(k, default) for k in candidate_effective_keys)
        cand_total = row_cache[cand_key]
        weighted_candidate_rate = (sum(key_weights.get(k, default) for k in effective_overlap) / cand_total
                                   if cand_total > 0 else len(effective_overlap) / max(1, len(candidate_effective_keys)))
    else:
        weighted_candidate_rate = weighted_rate(effective_overlap, candidate_effective_keys, key_weights)
    overlap_specificity = relation_overlap_specificity(effective_overlap, key_weights)
    weighted_tier = relation_weighted_tier(weighted_source_rate, weighted_candidate_rate, len(effective_overlap),
                                           overlap_specificity)
    if len(source_effective_keys) >= 100:
        required_match_count = LARGE_RELATION_MIN_EFFECTIVE_KEYS
        source_rate_pass = source_rate >= 0.40
        candidate_rate_pass = candidate_rate >= 0.40
        count_pass = len(effective_overlap) >= required_match_count
        # 今までの条件に加え、情報量で重み付けした一致率でも紐付けない水準でないこと。
        relation_gate = bool(count_pass and (source_rate_pass or candidate_rate_pass) and weighted_tier != "reject")
        threshold_label = (
            i18n.t('u9.relation_large_threshold', min_keys=LARGE_RELATION_MIN_EFFECTIVE_KEYS)
        )
    else:
        required_match_count = max(1, int((len(source_effective_keys) * 0.20) + 0.999999))
        source_rate_pass = source_rate >= 0.20
        candidate_rate_pass = candidate_rate >= 0.20
        count_pass = len(effective_overlap) >= required_match_count
        relation_gate = bool(count_pass and source_rate_pass and weighted_tier != "reject")
        threshold_label = i18n.t('u9.relation_small_threshold')
    return {
        "raw_source_keys": len(source_keys),
        "source_effective_keys": len(source_effective_keys),
        "candidate_effective_keys": len(candidate_effective_keys),
        "raw_overlap_keys": len(raw_overlap),
        "vanilla_carryover_keys": len(vanilla_overlap),
        "changed_base_overlap_keys": len(changed_base_overlap),
        "non_base_overlap_keys": len(non_base_overlap),
        "preverified_overlap_keys": len(preverified_overlap),
        "effective_overlap_keys": len(effective_overlap),
        "source_text_present_keys": source_text_present,
        "source_text_match_keys": source_text_matches,
        "source_text_mismatch_keys": source_text_mismatches,
        "effective_source_rate": source_rate,
        "effective_candidate_rate": candidate_rate,
        "required_match_count": required_match_count,
        "effective_count_pass": count_pass,
        "effective_source_rate_pass": source_rate_pass,
        "effective_candidate_rate_pass": candidate_rate_pass,
        "relation_gate": relation_gate,
        "threshold_label": threshold_label,
        "weighted_source_rate": weighted_source_rate,
        "weighted_candidate_rate": weighted_candidate_rate,
        "weighted_tier": weighted_tier,
        "overlap_specificity": overlap_specificity,
        "weighted": bool(key_weights),
        "_effective_overlap_set": effective_overlap,
        "_source_effective_set": source_effective_keys,
        "_candidate_effective_set": candidate_effective_keys,
        "_changed_base_set": changed_base,
    }


def _translation_mod_weight(source_name: str, source_keys: set, row: dict,
                            source_language_entries: Optional[dict] = None,
                            source_path: str = "",
                            source_profile: Optional[dict] = None, *, target_lang: str = "japanese", source_language_paths: Optional[dict] = None) -> dict:
    """Score a relation only after candidate-role and effective-key gates pass."""
    source_language_entries = dict(source_language_entries or {})
    if not source_language_entries:
        source_language_entries = {"english": {key: "" for key in set(source_keys or set())}, "simp_chinese": {}}
    evidence = translation_relation_evidence(source_language_entries, row, source_profile=source_profile, target_lang=target_lang)
    role = classify_translation_candidate_role(row, target_lang=target_lang, source_language_entries=source_language_entries, source_language_paths=source_language_paths)
    profile = dict(row.get("profile") or {})
    language_files = dict(row.get("language_files") or {})
    japanese_file_count = int(language_files.get(target_lang, row.get("japanese_files", 0)) or 0)
    non_japanese_loc_files = sum(int(value or 0) for lang, value in language_files.items() if lang != target_lang)
    non_loc = int(profile.get("non_localization_files", 0) or 0)
    gameplay_files = int(profile.get("gameplay_files", 0) or 0)
    gameplay_dirs = list(profile.get("gameplay_dirs") or [])
    other_files = int(profile.get("other_files", 0) or 0)
    loc_ratio = float(profile.get("localization_ratio", 0.0) or 0.0)
    pure_japanese_localization = bool(japanese_file_count > 0 and non_japanese_loc_files == 0 and non_loc == 0)
    if pure_japanese_localization:
        translation_only_points = 60.0
        structure_label = i18n.t('u9.structure_japanese_only_new.target', target_name=i18n.t("lang." + target_lang))
    elif non_loc == 0:
        translation_only_points = 30.0
        structure_label = i18n.t('u9.structure_localization_only_new')
    elif gameplay_files == 0 and other_files <= 3:
        translation_only_points = 27.5
        structure_label = i18n.t('u9.structure_helper_only_new.target', target_name=i18n.t("lang." + target_lang))
    elif gameplay_files == 0 and loc_ratio >= 0.80:
        translation_only_points = 22.5
        structure_label = i18n.t('u9.structure_localization_focused_new')
    elif loc_ratio >= 0.60:
        translation_only_points = 15.0
        structure_label = i18n.t('u9.structure_localization_dominant_new')
    elif loc_ratio >= 0.30:
        translation_only_points = 7.5
        structure_label = i18n.t('u9.structure_mixed_new')
    else:
        translation_only_points = 0.0
        structure_label = i18n.t('u9.structure_gameplay_new')

    if gameplay_files <= 0:
        low_gameplay_points = 10.0
    elif gameplay_files <= 5:
        low_gameplay_points = 5.0
    elif gameplay_files <= 25:
        low_gameplay_points = 2.5
    else:
        low_gameplay_points = 0.0

    source_norm = _normalize_mod_name_for_match(source_name, target_lang=target_lang)
    candidate_norm = _normalize_mod_name_for_match(str(row.get("mod", "")), target_lang=target_lang)
    name_match = bool(
        source_norm and candidate_norm and
        (source_norm == candidate_norm or
         (len(source_norm) >= 6 and source_norm in candidate_norm) or
         (len(candidate_norm) >= 6 and candidate_norm in source_norm))
    )
    dependency_match = False
    matched_dependency = ""
    for dependency in row.get("dependencies") or []:
        dependency_norm = _normalize_mod_name_for_match(str(dependency), target_lang=target_lang)
        if source_norm and dependency_norm and (
            source_norm == dependency_norm or source_norm in dependency_norm or dependency_norm in source_norm
        ):
            dependency_match = True
            matched_dependency = str(dependency)
            break
    dependency_points = 20.0 if dependency_match else 0.0
    folder_evidence = _localization_folder_name_evidence(source_name, row, target_lang=target_lang)
    localization_folder_points = float(folder_evidence.get("points", 0.0) or 0.0)
    folder_match = localization_folder_points > 0
    manual_translation = row.get("manual_role") == "translation"
    explicit_relation_evidence = bool(name_match or dependency_match or folder_match or manual_translation)
    base_relation_evidence = bool(name_match or dependency_match or manual_translation)
    translation_shape_gate = bool(
        role.get("candidate_localization_shape") != "self_localized" or explicit_relation_evidence
    )
    base_role_gate = bool(
        not role.get("candidate_base_translation") or base_relation_evidence
    )
    multi_sources = set(row.get("multi_translation_source_paths") or [])
    multi_relation_gate = bool(
        source_path and source_path in multi_sources and
        int(evidence.get("effective_overlap_keys", 0) or 0) >= LARGE_RELATION_MIN_EFFECTIVE_KEYS
    )
    weighted_tier = str(evidence.get("weighted_tier") or "auto")
    numeric_gate = bool(evidence.get("relation_gate") or (multi_relation_gate and weighted_tier != "reject"))
    final_gate = bool(numeric_gate and translation_shape_gate and base_role_gate and not role.get("candidate_rejected"))

    effective_overlap_n = int(evidence.get("effective_overlap_keys", 0) or 0)
    source_effective_n = int(evidence.get("source_effective_keys", 0) or 0)
    if final_gate:
        if source_effective_n >= 100:
            key_points = min(45.0, max(15.0, 15.0 + (effective_overlap_n - 50) * 0.30))
        else:
            key_points = max(15.0, float(evidence.get("effective_source_rate", 0.0) or 0.0) * 45.0)
    else:
        key_points = 0.0

    name_points = 10.0 if name_match else 0.0
    raw_score = (
        key_points + translation_only_points + dependency_points +
        low_gameplay_points + localization_folder_points + name_points
    )
    score = max(0.0, min(100.0, raw_score))
    if not final_gate:
        classification = "rejected"
    elif score >= 60.0:
        classification = "auto"
    elif score >= 40.0:
        classification = "candidate"
    else:
        classification = "rejected"
    if classification == "auto" and weighted_tier == "candidate" and not multi_relation_gate:
        classification = "candidate"  # 総合和訳（複数の元Modをまとめて訳したもの）は元Modごとの一致率が低くてよい

    reasons = [
        i18n.t('u9.relation_raw_keys', shared_keys=evidence['raw_overlap_keys'], excluded_keys=evidence['vanilla_carryover_keys']),
        (i18n.t('u9.relation_shared_breakdown', changed_base_keys=evidence['changed_base_overlap_keys'], non_base_keys=evidence['non_base_overlap_keys'])),
        (i18n.t('u9.relation_source_check', matched=evidence['source_text_match_keys'], mismatched=evidence['source_text_mismatch_keys'], missing_source_keys=max(0, evidence['preverified_overlap_keys'] - evidence['source_text_present_keys']))),
        (i18n.t('u9.relation_effective_keys', shared_keys=effective_overlap_n, source_percent=evidence['effective_source_rate']*100, candidate_percent=evidence['effective_candidate_rate']*100)),
        (i18n.t('u9.relation_gate', count_result='PASS' if evidence['effective_count_pass'] else 'FAIL', source_result='PASS' if evidence['effective_source_rate_pass'] else 'FAIL', candidate_result='PASS' if evidence['effective_candidate_rate_pass'] else 'FAIL')),
        (i18n.t('u9.relation_structure', base_keys=role['candidate_base_keys'], total_keys=role['candidate_total_keys'], base_percent=role['candidate_base_rate']*100, non_base_percent=role['candidate_non_base_rate']*100, paired_source_percent=role['candidate_paired_source_rate']*100)),
        i18n.t('u9.relation_role', classification=role['candidate_base_classification'], localization_kind=role['candidate_localization_shape']),
    ]
    reasons.append(
        i18n.t('u9.relation_weighted.target', source_percent=float(evidence.get('weighted_source_rate',0.0))*100, candidate_percent=float(evidence.get('weighted_candidate_rate',0.0))*100, level={"auto": i18n.t('u9.relation_auto_level'), "candidate": i18n.t('u9.relation_candidate_level'), "reject": i18n.t('u9.relation_reject_level')}.get(weighted_tier, weighted_tier), target_name=i18n.t("lang." + target_lang))
    )
    if multi_relation_gate:
        reasons.append(
                i18n.t('u9.relation_union_gate' if target_lang == 'japanese' else 'u9.relation_union_gate.language', target_name=i18n.t('lang.' + target_lang), percent=float(row.get('multi_translation_union_coverage', 0.0))*100)
        )
    if not translation_shape_gate:
        reasons.append(i18n.t('u9.relation_standalone_excluded.target', target_name=i18n.t("lang." + target_lang)))
    if not base_role_gate:
        reasons.append(i18n.t('u9.relation_base_excluded.target', target_name=i18n.t("lang." + target_lang)))
    if not numeric_gate:
        reasons.append(i18n.t('u9.relation_gate_failed'))
    if role.get("candidate_rejected") == "source_copy":
        reasons.append(i18n.t('u7.source_copy_rejected'))

    public_evidence = {key: value for key, value in evidence.items() if not key.startswith("_")}
    return {
        **public_evidence,
        **role,
        "score": score,
        "raw_score": raw_score,
        "classification": classification,
        "precision": float(evidence.get("effective_candidate_rate", 0.0) or 0.0),
        "coverage": float(evidence.get("effective_source_rate", 0.0) or 0.0),
        "source_match_ratio": float(evidence.get("effective_source_rate", 0.0) or 0.0),
        "weighted_coverage": float(evidence.get("weighted_source_rate", 0.0) or 0.0),
        "weighted_precision": float(evidence.get("weighted_candidate_rate", 0.0) or 0.0),
        "weighted_tier": weighted_tier,
        "overlap_keys": effective_overlap_n,
        "source_keys": source_effective_n,
        "japanese_keys": int(role.get("candidate_total_keys", 0) or 0),
        "ordinary_gate": bool(evidence.get("relation_gate")),
        "multi_translation_gate": multi_relation_gate,
        "translation_shape_gate": translation_shape_gate,
        "base_role_gate": base_role_gate,
        "final_relation_gate": final_gate,
        "key_points": key_points,
        "translation_only_points": translation_only_points,
        "dependency_points": dependency_points,
        "low_gameplay_points": low_gameplay_points,
        "localization_folder_points": localization_folder_points,
        "localization_folder_match": folder_evidence.get("matched_folder", ""),
        "localization_folder_match_type": folder_evidence.get("match_type", "none"),
        "dependency_match": dependency_match,
        "matched_dependency": matched_dependency,
        "profile": profile,
        "structure_label": structure_label,
        "japanese_localization_files": japanese_file_count,
        "non_japanese_localization_files": non_japanese_loc_files,
        "other_language_penalty": 0.0,
        "other_language_relations": [],
        "name_match": name_match,
        "name_points": name_points,
        "base_game_match_ratio": float(role.get("candidate_base_rate", 0.0) or 0.0),
        "base_game_match_keys": int(role.get("candidate_base_keys", 0) or 0),
        "base_game_penalty": 0.0,
        "reasons": reasons,
    }


def assign_translation_candidate_owners(source_roots: Iterable[Path], translation_index: Optional[List[dict]], *, target_lang: str = "japanese") -> List[dict]:
    """Annotate Japanese-only candidates that collectively translate several Mods."""
    if target_lang == "english":
        return []
    rows = [dict(row) for row in (translation_index or [])
            if row.get("target_lang", "japanese") == target_lang
            and not game_language_warning(target_lang, row.get("path"))]
    sources = []
    for root in source_roots or []:
        root = Path(root)
        if game_language_warning(target_lang, root):
            continue
        try:
            source_id = str(root.expanduser().resolve())
        except Exception:
            source_id = str(root)
        data = _collect_mod_language_entries(root, target_lang=target_lang)
        if data.get("source"):
            sources.append((source_id, _relation_source_languages(data, target_lang=target_lang)))
    # プール全体の Mod の原文（英語・中国語）のキーから、キーごとの情報量を計算して各候補に持たせる。
    # 日本語のキーは数えない（訳されたキーほど「よく出る共通キー」と見なされて軽くなってしまうため）。
    keys_by_mod: Dict[str, set] = {}
    for source_id, entries in sources:
        keys_by_mod.setdefault(source_id, set()).update(*entries.values())
    for row in rows:
        try:
            row_id = str(Path(row.get("path", "")).expanduser().resolve())
        except Exception:
            row_id = str(row.get("path", ""))
        for lang in (("english", "simp_chinese") if target_lang == "japanese"
                     else (row.get("source_language_entries") or {})):
            if lang == target_lang:
                continue
            entries = (row.get("source_language_entries") or {}).get(lang) or {}
            if entries:
                keys_by_mod.setdefault(row_id, set()).update(entries)
    pool_weights = relation_key_weights(keys_by_mod.values())
    for row in rows:
        row["relation_key_weights"] = pool_weights
    source_profile_cache = {}
    for row in rows:
        role = classify_translation_candidate_role(row, target_lang=target_lang)
        manual_translation = row.get("manual_role") == "translation"
        if role.get("candidate_localization_shape") == "self_localized" and not manual_translation:
            continue
        if role.get("candidate_base_translation") and not manual_translation:
            continue
        found = []  # (元Mod, 共通キー, 候補側の有効キー)
        for source_id, source_entries in sources:
            try:
                if Path(source_id).resolve() == Path(row.get("path", "")).resolve():
                    continue
            except Exception:
                pass
            profile_key = (
                source_id,
                str(row.get("base_game_name") or id(row.get("base_game_source_entries"))),
            )
            source_profile = source_profile_cache.get(profile_key)
            if source_profile is None:
                source_profile = prepare_translation_source_profile(
                    source_entries,
                    row.get("base_game_source_entries") or {},
                    set(row.get("base_game_keys") or set()),
                    target_lang=target_lang,
                )
                source_profile_cache[profile_key] = source_profile
            evidence = translation_relation_evidence(source_entries, row, source_profile=source_profile, target_lang=target_lang)
            if int(evidence.get("effective_overlap_keys", 0) or 0) < LARGE_RELATION_MIN_EFFECTIVE_KEYS:
                continue
            if evidence.get("weighted_tier") == "reject":
                continue  # 共通キーだけの重なりは総合和訳の元Modに数えない
            found.append((source_id, set(evidence.get("_effective_overlap_set") or set()),
                          set(evidence.get("_candidate_effective_set") or set())))
        # 総合和訳は、元Modごとに「ほかの元Modとは共有しない部分」を訳している。
        # どの元Modも同じ共通キー（国名など）で同じ部分を説明しているだけなら、総合和訳とは見なさない。
        key_owners: Dict[str, int] = {}
        for _sid, overlap, _cand in found:
            for k in overlap:
                key_owners[k] = key_owners.get(k, 0) + 1
        contributors = []
        overlap_union = set()
        candidate_universe = set()
        for source_id, overlap, cand in found:
            exclusive = sum(1 for k in overlap if key_owners.get(k) == 1)
            if exclusive < LARGE_RELATION_MIN_EFFECTIVE_KEYS:
                continue
            contributors.append(source_id)
            overlap_union.update(overlap)
            candidate_universe.update(cand)
        union_coverage = len(overlap_union) / max(1, len(candidate_universe))
        if len(contributors) >= 2 and union_coverage >= 0.70:
            row["multi_translation_source_paths"] = contributors
            row["multi_translation_union_keys"] = len(overlap_union)
            row["multi_translation_candidate_keys"] = len(candidate_universe)
            row["multi_translation_union_coverage"] = union_coverage
        else:
            row["multi_translation_source_paths"] = []
            row["multi_translation_union_keys"] = len(overlap_union)
            row["multi_translation_candidate_keys"] = len(candidate_universe)
            row["multi_translation_union_coverage"] = union_coverage
    return rows

def rank_external_japanese_translations(mod_root: Path, translation_index: Optional[List[dict]], *, target_lang: str = "japanese") -> List[dict]:
    """Return weighted Japanese-translation candidates ordered by score."""
    if not translation_index or target_lang == "english" or game_language_warning(target_lang, mod_root):
        return []
    mod_root = Path(mod_root)
    src_data = _collect_mod_language_entries(mod_root, target_lang=target_lang)
    source_entries = src_data.get("source", {})
    if not source_entries:
        return []
    source_keys = set(source_entries)
    source_name = detect_mod_name(mod_root)
    source_language_entries = _relation_source_languages(src_data, target_lang=target_lang)
    ranked = []
    source_profile_cache = {}
    try:
        source_id = str(mod_root.expanduser().resolve())
    except Exception:
        source_id = str(mod_root)
    for row in translation_index:
        if (row.get("target_lang", "japanese") != target_lang
                or game_language_warning(target_lang, row.get("path"))):
            continue
        try:
            cand_path = Path(row.get("path", ""))
            if cand_path.resolve() == mod_root.resolve():
                continue
        except Exception:
            continue
        manual_role = row.get("manual_role", "auto")
        manual_sources = set(row.get("manual_source_paths") or [])
        if manual_role == "source":
            continue
        if manual_role == "translation" and manual_sources and source_id not in manual_sources:
            continue
        profile_key = str(row.get("base_game_name") or id(row.get("base_game_source_entries")))
        source_profile = source_profile_cache.get(profile_key)
        if source_profile is None:
            source_profile = prepare_translation_source_profile(
                source_language_entries,
                row.get("base_game_source_entries") or {},
                set(row.get("base_game_keys") or set()),
                target_lang=target_lang,
            )
            source_profile_cache[profile_key] = source_profile
        weight = _translation_mod_weight(
            source_name,
            source_keys,
            row,
            source_language_entries=source_language_entries,
            source_path=source_id,
            source_profile=source_profile,
            target_lang=target_lang,
            source_language_paths=src_data.get("language_paths"),
        )
        if weight.get("candidate_rejected") == "source_copy":
            ranked.append({**row, **weight})
            continue
        if manual_role == "translation" and source_id in manual_sources:
            reasons = [i18n.t('u9.manual_relation_override.target', target_name=i18n.t("lang." + target_lang))] + list(weight.get("reasons") or [])
            weight = {**weight, "score": 100.0, "raw_score": max(100.0, float(weight.get("raw_score",0.0) or 0.0)),
                      "classification": "auto", "manual_relation": True, "reasons": reasons}
        elif manual_role == "translation" and weight.get("overlap_keys", 0) > 0:
            reasons = [i18n.t('u9.manual_translation_override.target', target_name=i18n.t("lang." + target_lang))] + list(weight.get("reasons") or [])
            weight = {**weight, "classification": ("auto" if weight.get("classification")=="auto" else "candidate"),
                      "manual_translation_role": True, "reasons": reasons}
        elif weight.get("overlap_keys", 0) <= 0:
            continue
        ranked.append({**row, **weight})
    ranked.sort(key=lambda x: (float(x.get("score", 0.0)), float(x.get("precision", 0.0)), float(x.get("coverage", 0.0))), reverse=True)
    return ranked


def find_external_japanese_translation(mod_root: Path, translation_index: Optional[List[dict]], *, target_lang: str = "japanese") -> Optional[dict]:
    """Find an automatically trusted separate Japanese translation Mod."""
    ranked = rank_external_japanese_translations(mod_root, translation_index, target_lang=target_lang)
    if not ranked:
        return None
    src_data = _collect_mod_language_entries(Path(mod_root), target_lang=target_lang)
    source_entries = src_data.get("source", {})
    # 自動で紐付けできる候補が複数あるときは、手動指定を最優先にし、次に元Modをいちばん多く
    # （情報量で重み付けして）訳しているものを選ぶ。構成の点数は同点のときの順位付けだけに使う。
    autos = [row for row in ranked if row.get("classification") == "auto"]
    autos.sort(key=lambda r: (bool(r.get("manual_relation")),
                              float(r.get("weighted_coverage", r.get("coverage", 0.0)) or 0.0),
                              float(r.get("score", 0.0) or 0.0)), reverse=True)
    for row in autos:
        cand_path = Path(row.get("path", ""))
        ja = row.get("japanese", {}) or {}
        _, language_by_key = _relation_source_view(
            _relation_source_languages(src_data, target_lang=target_lang), target_lang=target_lang)
        gaps = _external_gap_candidates(source_entries, ja, src_data.get("english", {}), src_data.get("simp_chinese", {}),
                                       target_lang=target_lang, source_language_by_key=language_by_key)
        return {
            "target_lang": target_lang,
            "mod": row.get("mod", cand_path.name),
            "path": str(cand_path),
            "localization": row.get("localization", ""),
            "coverage": row.get("coverage", 0.0),
            "precision": row.get("precision", 0.0),
            "overlap_keys": row.get("overlap_keys", 0),
            "source_keys": row.get("source_keys", len(source_entries)),
            "gap_count": len(gaps), "gaps": gaps, "complete": len(gaps) == 0,
            "score": row.get("score", 0.0), "classification": row.get("classification", "auto"),
            "weighted_coverage": row.get("weighted_coverage", row.get("coverage", 0.0)),
            "weighted_precision": row.get("weighted_precision", row.get("precision", 0.0)),
            "reasons": list(row.get("reasons") or []), "profile": dict(row.get("profile") or {}),
        }
    return None

def analyze_external_translation_coverage(source_mod_root: Path, japanese_mod_root: Path, *, target_lang: str = "japanese") -> dict:
    """Compare one source mod's English/Chinese union with a separate Japanese mod."""
    source_data = _collect_mod_language_entries(Path(source_mod_root), target_lang=target_lang)
    japanese_data = _collect_mod_language_entries(Path(japanese_mod_root), target_lang=target_lang)
    source_entries = source_data.get("source", {})
    japanese_entries = japanese_data.get("japanese", {})
    _, language_by_key = _relation_source_view(
        _relation_source_languages(source_data, target_lang=target_lang), target_lang=target_lang)
    gaps = _external_gap_candidates(
        source_entries, japanese_entries,
        source_data.get("english", {}), source_data.get("simp_chinese", {}), target_lang=target_lang,
        source_language_by_key=language_by_key)
    result = {
        "target_lang": target_lang,
        "gap_count": len(gaps),
        "gaps": gaps,
        "gap_reason": gap_reason_text(gaps, target_lang=target_lang),
        "complete": len(gaps) == 0,
        "source_keys": len(source_entries),
        "japanese_keys": len(japanese_entries),
    }
    warning = game_language_warning(target_lang, source_mod_root) or game_language_warning(target_lang, japanese_mod_root)
    if warning:
        result.update({"unsupported_game_language": True, "message": warning, "complete": False})
    return result


def analyze_mod_translation_status(mod_root: Path, preferred_source: str = "english", translation_index: Optional[List[dict]] = None, *, target_lang: str = "japanese") -> dict:
    """Return a mod-level Japanese translation status without invoking an LLM.

    If ``translation_index`` is supplied, a separate Japanese translation mod is also
    detected and classified as complete/incomplete.
    """
    mod_root = Path(mod_root)
    loc = mod_localization_root(mod_root)
    name = detect_mod_name(mod_root)
    result = {
        "target_lang": target_lang,
        "mod": name,
        "path": str(mod_root),
        "localization": str(loc) if loc else "",
        "status": "不明",
        "message_parts": [ui_status.message_part('u9.mod_localization_missing', mod_name=name)],
        "message": i18n.t('u9.mod_localization_missing', mod_name=name),
        "source_files": 0,
        "simp_chinese_files": 0,
        "simp_chinese_keys": 0,
        "japanese_files": 0,
        "source_keys": 0,
        "japanese_keys": 0,
        "gap_count": 0,
        "candidates": [],
        "external_translation_mod": "",
        "external_translation_path": "",
        "external_translation_localization": "",
        "external_translation_gap_count": 0,
        "external_translation_complete": False,
        "external_translation_gaps": [],
        "external_translation_score": 0.0,
        "external_translation_confidence": "",
        "external_translation_reasons": [],
        "translation_candidate_mod": "",
        "translation_candidate_path": "",
        "translation_candidate_score": 0.0,
        "translation_candidate_precision": 0.0,
        "translation_candidate_coverage": 0.0,
        "translation_candidate_reasons": [],
        "translation_format_profile": {},
        "translation_warnings": [],
    }
    result["message"] = ui_status.build_message(result["message_parts"])
    language_warning = game_language_warning(target_lang, mod_root)
    if language_warning:
        result["unsupported_game_language"] = True
    if target_lang == "english":
        result["external_check_skipped"] = "english_target"
    if not loc:
        return _translation_status_language_notice(result, mod_root, target_lang=target_lang)

    english_keys = set()
    english_entries = {}
    simp_chinese_keys = set()
    japanese_keys = set()
    english_files = 0
    simp_chinese_files = 0
    japanese_files = 0
    other_source_keys = set()
    other_source_files = 0
    for f in gather_yml_files(loc):
        try:
            lang, entries, _ = parse_localization_file(f)
        except Exception:
            continue
        if lang == target_lang:
            japanese_files += 1
            japanese_keys.update(entries.keys())
        elif lang == "english":
            english_files += 1
            english_keys.update(entries.keys())
            english_entries.update(entries)
        elif lang == "simp_chinese":
            simp_chinese_files += 1
            simp_chinese_keys.update(entries.keys())
        elif target_lang != "japanese" and lang in KNOWN_SOURCE_LANGS:
            other_source_files += 1
            other_source_keys.update(entries)

    source_keys = english_keys | simp_chinese_keys | other_source_keys
    language_fields = {"target_lang": target_lang} if target_lang != "japanese" else {}
    candidates = scan_translation_gaps(loc, preferred_source=preferred_source, **language_fields)
    origin_counts = gap_origin_counts(candidates)
    result.update({
        "source_files": english_files + simp_chinese_files + other_source_files,
        "english_files": english_files,
        "english_keys": len(english_keys),
        "simp_chinese_files": simp_chinese_files,
        "simp_chinese_keys": len(simp_chinese_keys),
        "japanese_files": japanese_files,
        "source_keys": len(source_keys),
        "japanese_keys": len(japanese_keys),
        "english_only_keys": len(english_keys - simp_chinese_keys),
        "chinese_only_keys": len(simp_chinese_keys - english_keys),
        "gap_count": len(candidates),
        "gap_origin_counts": origin_counts,
        "gap_reason": gap_reason_text(candidates, target_lang=target_lang),
        "candidates": candidates,
    })
    format_profile = translation_localization_format_profile(mod_root, english_entries) if target_lang == "japanese" else {}
    result["translation_format_profile"] = format_profile

    external_allowed = target_lang != "english" and not language_warning
    external = find_external_japanese_translation(mod_root, translation_index, **language_fields) if external_allowed else None
    review_candidate = None
    if not external and translation_index and external_allowed:
        try:
            ranked_review = rank_external_japanese_translations(mod_root, translation_index, **language_fields)
            review_candidate = next((x for x in ranked_review if x.get("classification") == "candidate"), None)
        except Exception:
            review_candidate = None
    if review_candidate:
        result.update({
            "translation_candidate_mod": review_candidate.get("mod", ""),
            "translation_candidate_path": review_candidate.get("path", ""),
            "translation_candidate_score": review_candidate.get("score", 0.0),
            "translation_candidate_precision": review_candidate.get("precision", 0.0),
            "translation_candidate_coverage": review_candidate.get("coverage", 0.0),
            "translation_candidate_weighted_coverage": review_candidate.get("weighted_coverage", review_candidate.get("coverage", 0.0)),
            "translation_candidate_weighted_precision": review_candidate.get("weighted_precision", review_candidate.get("precision", 0.0)),
            "translation_candidate_reasons": list(review_candidate.get("reasons") or []),
        })
    if external:
        result.update({
            "external_translation_mod": external.get("mod", ""),
            "external_translation_path": external.get("path", ""),
            "external_translation_localization": external.get("localization", ""),
            "external_translation_gap_count": external.get("gap_count", 0),
            "external_translation_complete": bool(external.get("complete")),
            "external_translation_gaps": external.get("gaps", []),
            "external_translation_coverage": external.get("coverage", 0.0),
            "external_translation_precision": external.get("precision", 0.0),
            "external_translation_score": external.get("score", 0.0),
            "external_translation_weighted_coverage": external.get("weighted_coverage", external.get("coverage", 0.0)),
            "external_translation_weighted_precision": external.get("weighted_precision", external.get("precision", 0.0)),
            "external_translation_confidence": external.get("classification", "auto"),
            "external_translation_reasons": list(external.get("reasons") or []),
        })

    if not source_keys:
        result["status"] = "対象なし"
        result["message_parts"] = [ui_status.message_part(
            'u9.mod_no_sources' if target_lang == "japanese" else 'u9.mod_no_other_sources',
            mod_name=name, target_name=target_lang)]
        result["message"] = ui_status.build_message(result["message_parts"])
    elif japanese_files > 0 and japanese_keys and not candidates:
        result["status"] = "翻訳あり"
        result["message_parts"] = [ui_status.message_part('u9.mod_translated.target', mod_name=name, target_name=target_lang)]
        result["message"] = ui_status.build_message(result["message_parts"])
        if external:
            result["message_parts"].append(ui_status.message_part('u9.mod_external_also.target', translation_mod_name=external['mod'], target_name=target_lang))
            result["message"] = ui_status.build_message(result["message_parts"])
    elif external and external.get("complete"):
        result["status"] = "別Modで完全翻訳"
        result["gap_count"] = 0
        # The source mod's own localization may contain no Japanese files at all.
        # Once a separate translation mod covers the effective key set completely,
        # those source-side candidates are not real gaps and must not reach the LLM/UI.
        result["candidates"] = []
        result["message_parts"] = [ui_status.message_part('u9.mod_external_complete.target', mod_name=name, translation_mod_name=external['mod'], target_name=target_lang)]
        result["message"] = ui_status.build_message(result["message_parts"])
    elif external:
        result["status"] = "別Mod翻訳・欠損"
        result["gap_count"] = int(external.get("gap_count", 0))
        result["candidates"] = list(external.get("gaps", []))
        gap_counts = gap_origin_counts(result["candidates"])
        result["message_parts"] = [ui_status.message_part(("u9.mod_external_gaps_" + ("_".join(origin for origin in ("english_only", "chinese_only", "shared", "other") if gap_counts[origin]) or "none")) + ".target", name=name, mod=external["mod"], gap_count=result["gap_count"], **{origin: gap_counts[origin] for origin in ("english_only", "chinese_only", "shared", "other") if gap_counts[origin]}, target_name=target_lang)]
        result["message"] = ui_status.build_message(result["message_parts"])
    elif japanese_files == 0 or not japanese_keys:
        result["status"] = "翻訳なし"
        result["message_parts"] = [ui_status.message_part('u9.mod_no_translation.target', mod_name=name, target_name=target_lang)]
        result["message"] = ui_status.build_message(result["message_parts"])
    elif candidates:
        result["status"] = "欠損あり"
        gap_counts = gap_origin_counts(candidates)
        result["message_parts"] = [ui_status.message_part(("u9.mod_translation_gaps_" + ("_".join(origin for origin in ("english_only", "chinese_only", "shared", "other") if gap_counts[origin]) or "none")) + ".target", name=name, gap_count=len(candidates), **{origin: gap_counts[origin] for origin in ("english_only", "chinese_only", "shared", "other") if gap_counts[origin]}, target_name=target_lang)]
        result["message"] = ui_status.build_message(result["message_parts"])
    else:
        result["status"] = "翻訳あり"
        result["message_parts"] = [ui_status.message_part('u9.mod_translated_fallback.target', mod_name=name, target_name=target_lang)]
        result["message"] = ui_status.build_message(result["message_parts"])
    if review_candidate and not external:
        result["message_parts"].append(ui_status.message_part('u9.mod_review_candidate.target', mod_name=review_candidate.get('mod',''), score=float(review_candidate.get('score',0.0) or 0.0), target_name=target_lang))
        result["message"] = ui_status.build_message(result["message_parts"])
    warnings = translation_localization_warnings(
        format_profile,
        japanese_files=japanese_files,
        has_review_candidate=bool(review_candidate),
        has_external_translation=bool(external),
    ) if target_lang == "japanese" else []
    result["translation_warnings"] = warnings
    result["translation_warning_ids"] = []
    if format_profile.get("legacy_english_japanese_layout"):
        result["translation_warning_ids"].append("legacy")
    if (format_profile.get("translation_hint")
            and (format_profile.get("legacy_english_japanese_layout") or japanese_files > 0)
            and review_candidate and not external):
        result["translation_warning_ids"].append("source")
    result = apply_translation_warning_status(result)
    return _translation_status_language_notice(result, mod_root, target_lang=target_lang)


def _translation_status_language_notice(result: dict, mod_root: Path, *, target_lang: str = "japanese") -> dict:
    target_name = target_lang
    for part in result.get("message_parts") or []:
        part["fields"]["target_name"] = target_name
    if result.get("external_check_skipped"):
        result["message_parts"].append(ui_status.message_part("u9.external_english_skipped", target_name=target_name))
    if result.get("unsupported_game_language"):
        game = game_for_translation(mod_root)
        supported = GAME_LANGUAGES.get(game) or ()
        result["message_parts"].append(ui_status.message_part(
            "u9.unsupported_game_language", game=game, target_name=target_name, target_lang=target_lang,
            supported_game=game, supported_languages=list(supported)))
    result["message"] = ui_status.build_message(result.get("message_parts"))
    return result

# ---------------------------------------------------------------------------
# Automatic Paradox / Steam mod-location discovery
# ---------------------------------------------------------------------------

PARADOX_STEAM_GAMES = {
    "Crusader Kings III": {"appid": "1158310", "docs": ["Crusader Kings III"]},
    "Victoria 3": {"appid": "529340", "docs": ["Victoria 3"]},
    "Hearts of Iron IV": {"appid": "394360", "docs": ["Hearts of Iron IV"]},
    "Stellaris": {"appid": "281990", "docs": ["Stellaris"]},
    "Europa Universalis V": {"appid": "3450310", "docs": ["Europa Universalis V"]},
}


def enabled_mod_load_order(mod_root: Path, game_documents_dir: Optional[Path] = None) -> List[dict]:
    """Return enabled Mods in launcher order for the game owning ``mod_root``.

    Descriptor contents are treated only as data. Missing or malformed launcher
    files produce an empty list so overwrite checks never make normal translation
    unavailable.
    """
    mod_root = Path(mod_root)
    game_dir = Path(game_documents_dir) if game_documents_dir else None
    if game_dir is None:
        normalized = str(mod_root).replace("\\", "/")
        game = next((cfg for cfg in PARADOX_STEAM_GAMES.values()
                     if f"/workshop/content/{cfg['appid']}/" in normalized), None)
        if not game:
            return []
        candidates = [
            Path.home() / "Documents" / "Paradox Interactive" / docs_name
            for docs_name in game.get("docs", [])
        ]
        game_dir = next((p for p in candidates if (p / "dlc_load.json").is_file()), None)
    if not game_dir:
        return []
    load_file = Path(game_dir) / "dlc_load.json"
    try:
        enabled = json.loads(load_file.read_text(encoding="utf-8-sig")).get("enabled_mods", [])
    except Exception:
        return []
    rows = []
    for position, raw_descriptor in enumerate(enabled):
        descriptor = Path(game_dir) / str(raw_descriptor)
        try:
            text = descriptor.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        match = re.search(r'(?im)^\s*path\s*=\s*["\']([^"\']+)["\']', text)
        if not match:
            continue
        root = Path(match.group(1)).expanduser()
        if not root.is_absolute():
            root = (Path(game_dir) / root).resolve()
        if not root.is_dir():
            continue
        rows.append({
            "position": position,
            "path": str(root),
            "mod": detect_mod_name(root),
            "descriptor": str(descriptor),
        })
    return rows


def find_later_localization_path_conflicts(mod_root: Path, relative_paths: Iterable[Path],
                                           game_documents_dir: Optional[Path] = None) -> List[dict]:
    """Find enabled later Mods that mask the same localization virtual paths."""
    mod_root = Path(mod_root)
    try:
        source_id = str(mod_root.expanduser().resolve())
    except Exception:
        source_id = str(mod_root)
    order = enabled_mod_load_order(mod_root, game_documents_dir=game_documents_dir)
    source_row = next((row for row in order if str(Path(row["path"]).resolve()) == source_id), None)
    if not source_row:
        return []
    safe_paths = []
    for raw in relative_paths or []:
        rel = Path(raw)
        if rel.is_absolute() or ".." in rel.parts:
            continue
        if rel not in safe_paths:
            safe_paths.append(rel)
    try:
        source_data = _collect_mod_language_entries(mod_root)
        source_keys = set(source_data.get("source") or {})
    except Exception:
        source_keys = set()
    conflicts = []
    for row in order:
        if int(row["position"]) <= int(source_row["position"]):
            continue
        candidate_root = Path(row["path"])
        loc = mod_localization_root(candidate_root)
        if not loc:
            continue
        matched = [rel for rel in safe_paths if (loc / rel).is_file()]
        if not matched:
            continue
        candidate_keys = set()
        for rel in matched:
            try:
                _lang, entries, _lines = parse_localization_file(loc / rel)
                candidate_keys.update(entries)
            except Exception:
                continue
        overlap = source_keys & candidate_keys
        profile = translation_localization_format_profile(candidate_root, english_entries={})
        conflicts.append({
            **row,
            "localization": str(loc),
            "relative_paths": [str(path) for path in matched],
            "path_match_count": len(matched),
            "source_position": int(source_row["position"]),
            "translation_hint": bool(profile.get("translation_hint")),
            "descriptor_tags": list(profile.get("descriptor_tags") or []),
            "source_keys": len(source_keys),
            "candidate_keys": len(candidate_keys),
            "shared_keys": len(overlap),
            "source_only_keys": len(source_keys - candidate_keys),
            "candidate_only_keys": len(candidate_keys - source_keys),
            "stale_translation_candidate": bool(profile.get("translation_hint") and overlap),
        })
    if conflicts:
        effective_position = max(int(row["position"]) for row in conflicts)
        for row in conflicts:
            row["effective"] = int(row["position"]) == effective_position
    return conflicts


def _windows_drive_roots() -> List[Path]:
    """Return currently mounted Windows drive roots (C:\\, D:\\, ...)."""
    roots: List[Path] = []
    if not sys.platform.startswith("win"):
        return roots
    try:
        import ctypes
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        for i in range(26):
            if mask & (1 << i):
                roots.append(Path(f"{chr(65+i)}:\\\\"))
    except Exception:
        for i in range(26):
            p = Path(f"{chr(65+i)}:\\\\")
            try:
                if p.exists():
                    roots.append(p)
            except Exception:
                pass
    return roots


def _mounted_volume_roots(home: Optional[Path] = None, platform: Optional[str] = None) -> List[Path]:
    """Return likely roots of secondary/internal/external volumes without deep scanning."""
    home = Path(home or Path.home())
    platform = platform or sys.platform
    roots: List[Path] = []
    if platform.startswith("win"):
        roots.extend(_windows_drive_roots())
    elif platform == "darwin":
        volumes = Path("/Volumes")
        if volumes.is_dir():
            try:
                roots.extend(p for p in volumes.iterdir() if p.is_dir())
            except OSError:
                pass
    else:
        candidates = [Path("/mnt"), Path("/media"), Path("/run/media")]
        for base in candidates:
            if not base.is_dir():
                continue
            try:
                for p in base.iterdir():
                    if not p.is_dir():
                        continue
                    roots.append(p)
                    # Linux desktop mounts are often /media/$USER/<volume>.
                    try:
                        if p.name == home.name or base.name in {"media"}:
                            roots.extend(c for c in p.iterdir() if c.is_dir())
                    except OSError:
                        pass
            except OSError:
                pass
    # Deduplicate while keeping order.
    seen = set(); out = []
    for p in roots:
        key = str(p).lower()
        if key not in seen:
            seen.add(key); out.append(p)
    return out


def _shallow_steam_library_candidates(volume_root: Path) -> List[Path]:
    """Find Steam library roots on a volume using only a shallow, bounded scan.

    This deliberately avoids recursive whole-drive searching. It checks common names and
    first-level directories that already contain a steamapps folder.
    """
    volume_root = Path(volume_root)
    candidates: List[Path] = []
    common_names = (
        "Steam", "SteamLibrary", "steam", "steamlibrary",
        "Games/Steam", "Games/SteamLibrary",
        "Program Files (x86)/Steam", "Program Files/Steam",
    )
    for rel in common_names:
        p = volume_root / rel
        if (p / "steamapps").is_dir():
            candidates.append(p)
    if (volume_root / "steamapps").is_dir():
        candidates.append(volume_root)
    # Also inspect first-level folders only. This catches custom names such as D:\\GameSSD.
    try:
        children = list(volume_root.iterdir())[:256]
    except Exception:
        children = []
    for child in children:
        try:
            if child.is_dir() and (child / "steamapps").is_dir():
                candidates.append(child)
        except OSError:
            continue
    seen = set(); out = []
    for p in candidates:
        try:
            key = str(p.resolve()).lower()
        except Exception:
            key = str(p).lower()
        if key not in seen:
            seen.add(key); out.append(p)
    return out


def _steam_root_candidates(home: Optional[Path] = None, platform: Optional[str] = None,
                           scan_other_volumes: bool = True) -> List[Path]:
    """Return likely Steam installation/library roots for the current OS.

    Besides standard locations this can discover Steam libraries on other drives/SSDs.
    The extra scan is intentionally shallow so it remains practical on large disks.
    """
    home = Path(home or Path.home())
    platform = platform or sys.platform
    out: List[Path] = []
    if platform == "darwin":
        out += [home / "Library/Application Support/Steam"]
    elif platform.startswith("win"):
        import os
        for env in ("PROGRAMFILES(X86)", "PROGRAMFILES"):
            base = os.environ.get(env)
            if base:
                out.append(Path(base) / "Steam")
        out += [home / "AppData/Local/Steam"]
    else:
        out += [home / ".local/share/Steam", home / ".steam/steam", home / ".steam/root"]

    if scan_other_volumes:
        for volume in _mounted_volume_roots(home, platform):
            out.extend(_shallow_steam_library_candidates(volume))

    seen = set(); result = []
    for p in out:
        key = str(p).lower()
        if key not in seen:
            seen.add(key); result.append(p)
    return result

def _parse_steam_libraryfolders(vdf_path: Path) -> List[Path]:
    """Best-effort parser for Steam libraryfolders.vdf across old/new formats."""
    try:
        text = Path(vdf_path).read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return []
    libs: List[Path] = []
    # New format: "path" "D:\\SteamLibrary". Old format: "1" "D:\\SteamLibrary".
    patterns = [
        r'"path"\s+"([^"]+)"',
        r'^\s*"\d+"\s+"([^"]+)"\s*$',
    ]
    for pat in patterns:
        for m in re.finditer(pat, text, flags=re.I | re.M):
            raw = m.group(1).replace('\\\\', '\\')
            p = Path(raw)
            if p not in libs:
                libs.append(p)
    return libs


def discover_steam_libraries(home: Optional[Path] = None, platform: Optional[str] = None,
                             extra_roots: Optional[Iterable[Path]] = None) -> List[Path]:
    """Discover Steam library roots, including libraries registered in libraryfolders.vdf."""
    roots = list(extra_roots or []) + _steam_root_candidates(home, platform)
    libs: List[Path] = []
    for root in roots:
        root = Path(root)
        if root.exists() and root not in libs:
            libs.append(root)
        vdf = root / "steamapps/libraryfolders.vdf"
        for lib in _parse_steam_libraryfolders(vdf):
            if lib.exists() and lib not in libs:
                libs.append(lib)
    return libs


def _mod_root_counts(parent: Path) -> tuple[int, int]:
    """Return display and legacy selection counts in one shallow scan."""
    displayed = default = 0
    selection_stopped = False
    try:
        for child in Path(parent).iterdir():
            try:
                if not child.is_dir():
                    continue
                legacy = _existing_localization_dir(child) is not None or (child / "descriptor.mod").exists()
            except OSError:
                # Only the legacy selection count stopped at the first error.
                selection_stopped = True
                continue
            if legacy:
                displayed += 1
                if not selection_stopped:
                    default += 1
            else:
                try:
                    if (child / ".metadata" / "metadata.json").is_file():
                        displayed += 1
                except OSError:
                    continue
    except OSError:
        pass
    return displayed, default


def _count_mod_roots_fast(parent: Path) -> int:
    return _mod_root_counts(parent)[1]


def _paradox_documents_root(home: Path) -> Path:
    return home / "Documents" / "Paradox Interactive"


def discover_paradox_mod_locations(home: Optional[Path] = None, platform: Optional[str] = None,
                                   extra_steam_roots: Optional[Iterable[Path]] = None) -> List[dict]:
    """Discover selectable Paradox mod locations on macOS, Windows and Linux.

    Returned rows contain: game, kind, path, appid, mod_count, default_count.
    Sources include Steam Workshop libraries and Paradox user-mod folders.
    """
    home = Path(home or Path.home())
    results: List[dict] = []
    seen = set()

    def add(game: str, kind: str, path: Path, appid: str = ""):
        path = Path(path)
        if not path.is_dir():
            return
        try:
            resolved = str(path.resolve())
        except Exception:
            resolved = str(path)
        key = (game, kind, resolved)
        if key in seen:
            return
        seen.add(key)
        mod_count, default_count = _mod_root_counts(path)
        results.append({
            "game": game,
            "kind": kind,
            "path": resolved,
            "appid": appid,
            "mod_count": mod_count,
            "default_count": default_count,
        })

    # Steam Workshop locations in every registered library.
    for lib in discover_steam_libraries(home, platform, extra_roots=extra_steam_roots):
        steamapps = lib / "steamapps"
        for game, meta in PARADOX_STEAM_GAMES.items():
            appid = meta["appid"]
            workshop = steamapps / "workshop" / "content" / appid
            if workshop.is_dir():
                add(game, "Steam Workshop", workshop, appid)

    # Paradox launcher / manually installed user mods.
    docs_root = _paradox_documents_root(home)
    for game, meta in PARADOX_STEAM_GAMES.items():
        for docs_name in meta.get("docs", []):
            mod_dir = docs_root / docs_name / "mod"
            if mod_dir.is_dir():
                add(game, "ローカルMod", mod_dir, meta["appid"])

    return sorted(results, key=lambda x: (x["game"].lower(), x["kind"], x["path"].lower()))


# ---------------------------------------------------------------------------
# 紐付けレポート（元Mod ⇔ 日本語化Mod の紐付けを一覧にし、ズレていそうなものに印を付ける）
# ---------------------------------------------------------------------------

# 元Mod側のキーのうち日本語化Modにもある割合がこれより低い紐付けは「要確認」にする。
RELATION_REPORT_LOW_COVERAGE = 0.20
_RELATION_NAME_STOPWORDS = {
    "japanese", "japan", "translation", "translated", "localisation", "localization", "mod", "mods",
    "the", "and", "for", "jp", "ja", "jpn", "日本語化", "日本語", "翻訳", "和訳",
}


def mod_location_kind(path: str) -> str:
    """Mod の保管場所の種類（Steam Workshop / ローカル）。"""
    raw = str(path or "").replace("\\", "/").lower()
    if not raw:
        return ""
    return "Steam Workshop" if "/workshop/content/" in raw else i18n.t('u9.local_location')


def _relation_name_tokens(name: str, *, target_lang: str = "japanese") -> set:
    low = str(name or "").lower()
    words = set(re.findall(r"[a-z0-9]{3,}", low))
    words |= set(re.findall(r"[぀-ヿ一-鿿]{2,}", low))
    stopwords = _RELATION_NAME_STOPWORDS
    if target_lang != "japanese":
        stopwords = {"translation", "translated", "localisation", "localization", "mod", "mods",
                     "the", "and", "for", target_lang}
        words = set(re.findall(r"[^\W_]{3,}", low))
    return {w for w in words if w not in stopwords}


def _relation_names_look_related(a: str, b: str, *, target_lang: str = "japanese") -> Optional[bool]:
    """名前に共通の語があれば True、無ければ False、判断できなければ None。"""
    ta, tb = _relation_name_tokens(a, target_lang=target_lang), _relation_name_tokens(b, target_lang=target_lang)
    if not ta or not tb:
        return None
    if ta & tb:
        return True
    na = re.sub(r"\W+", "", str(a or "").lower()); nb = re.sub(r"\W+", "", str(b or "").lower())
    return bool(na and nb and (na in nb or nb in na))


def _relation_report_target_fields(*, target_lang: str = "japanese") -> Tuple[str, str, str]:
    target_name = i18n.t_lang("japanese", "lang." + target_lang)
    return tuple(i18n.t_lang("japanese", key, target_name=target_name) for key in (
        "u9.report_target_match_field", "u9.report_target_weighted_field", "u9.report_target_mod_field"))


def build_relation_report(results: Iterable[dict], *, target_lang: str = "japanese") -> dict:
    """翻訳状況の調査結果から、紐付けの一覧（rows）と日本語化Modごとの集計（by_translation）を作る。"""
    target_match_field, target_weighted_field, target_mod_field = _relation_report_target_fields(target_lang=target_lang)
    rows = []
    for r in results or []:
        if not r.get("path"):
            continue
        # 種別は ID（_kind_id）で判断する。「種別」の欄は表示とレポート用の文。
        relation_kinds = {"auto": i18n.t('u9.automatic_link'), "candidate": i18n.t('u9.candidate_link'), "": ""}
        if r.get("unsupported_game_language") or target_lang == "english":
            prefix, kind_id = "", ""
        elif r.get("external_translation_mod"):
            prefix, kind_id = "external_translation", "auto"
            if r.get("external_translation_confidence") == "candidate":
                kind_id = "candidate"
        elif r.get("translation_candidate_mod"):
            prefix, kind_id = "translation_candidate", "candidate"
        else:
            prefix, kind_id = "", ""
        kind = relation_kinds[kind_id]
        get = (lambda k, d=None: r.get(f"{prefix}_{k}", d)) if prefix else (lambda k, d=None: d)
        target_path = str(get("path", "") or "")
        coverage = float(get("coverage", 0.0) or 0.0)
        precision = float(get("precision", 0.0) or 0.0)
        w_coverage = float(get("weighted_coverage", coverage) or 0.0)
        w_precision = float(get("weighted_precision", precision) or 0.0)
        reasons = [str(x) for x in (get("reasons", []) or [])]
        rows.append({
            "ゲーム": str(r.get("game") or ""),
            "元Mod": str(r.get("mod") or ""),
            "元Modの保管場所": mod_location_kind(r.get("path", "")),
            "状態": str(r.get("status") or ""),
            "紐付け先": str(get("mod", "") or ""),
            "紐付け先の保管場所": mod_location_kind(target_path),
            "種別": kind,
            "_kind_id": kind_id,
            "点数": round(float(get("score", 0.0) or 0.0), 1) if prefix else "",
            "元Mod側の一致率": f"{coverage*100:.1f}%" if prefix else "",
            target_match_field: f"{precision*100:.1f}%" if prefix else "",
            "重み付き一致率（元Mod側）": f"{w_coverage*100:.1f}%" if prefix else "",
            target_weighted_field: f"{w_precision*100:.1f}%" if prefix else "",
            "要確認": "",
            "根拠": " / ".join(reasons[:6]),
            "元Modの場所": str(r.get("path") or ""),
            "紐付け先の場所": target_path,
            "_coverage": w_coverage,
        })

    by_target: Dict[str, list] = {}
    for row in rows:
        if row["紐付け先の場所"]:
            by_target.setdefault(row["紐付け先の場所"], []).append(row)

    for row in rows:
        flags = []
        if not row["紐付け先"]:
            row["要確認"] = ""
            continue
        if row["_kind_id"] == "candidate":
            flags.append(i18n.t('u9.report_candidate_only'))
        if row["_coverage"] < RELATION_REPORT_LOW_COVERAGE:
            flags.append(i18n.t('u9.report_low_match', percent=row['重み付き一致率（元Mod側）']))
        related = _relation_names_look_related(row["元Mod"], row["紐付け先"], target_lang=target_lang)
        if related is False:
            flags.append(i18n.t('u9.report_names_unrelated'))
        linked = by_target.get(row["紐付け先の場所"], [])
        auto_links = [x for x in linked if x["_kind_id"] == "auto"]
        # 自動の紐付けが2つ以上あるとき、または候補が「すでに別の元Modに使われている日本語化Mod」を指すとき。
        if len(linked) > 1 and (len(auto_links) > 1 or row["_kind_id"] != "auto"):
            flags.append(i18n.t('u9.report_multiple_sources.target', target_name=i18n.t("lang." + target_lang)))
        row["要確認"] = "、".join(flags)

    by_translation = []
    for target_path, linked in sorted(by_target.items(), key=lambda kv: kv[1][0]["紐付け先"].lower()):
        by_translation.append({
            target_mod_field: linked[0]["紐付け先"],
            "保管場所": linked[0]["紐付け先の保管場所"],
            "元Modの数": len(linked),
            "元Mod": "、".join(f"{x['元Mod']}（{x['種別'] or '—'}）" for x in linked),
            "場所": target_path,
        })
    for row in rows:
        row.pop("_coverage", None)
        row.pop("_kind_id", None)
    rows.sort(key=lambda x: (0 if x["要確認"] else 1, x["ゲーム"], x["元Mod"].lower()))
    return {"rows": rows, "by_translation": by_translation, "target_lang": target_lang}


def relation_report_csv(report: dict) -> str:
    import csv, io
    rows = report.get("rows") or []
    buf = io.StringIO()
    fields = list(rows[0].keys()) if rows else ["ゲーム", "元Mod", "紐付け先", "要確認"]
    w = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    column_keys = {"ゲーム": "u9.column_game", "元Mod": "u9.column_source_mod", "元Modの保管場所": "u9.column_source_storage", "状態": "u9.column_status", "紐付け先": "u9.column_linked_mod", "紐付け先の保管場所": "u9.column_linked_storage", "種別": "u9.column_type", "点数": "u9.column_score", "元Mod側の一致率": "u9.column_source_match", "日本語化Mod側の一致率": "u9.column_translation_match", "重み付き一致率（元Mod側）": "u9.column_source_weighted", "重み付き一致率（日本語化Mod側）": "u9.column_translation_weighted", "要確認": "u9.column_review", "根拠": "u9.column_evidence", "元Modの場所": "u9.column_source_path", "紐付け先の場所": "u9.column_linked_path"}
    target_lang = report.get("target_lang", "japanese")
    if target_lang != "japanese":
        target_match_field, target_weighted_field, _ = _relation_report_target_fields(target_lang=target_lang)
        column_keys[target_match_field] = "u9.column_translation_match.target"
        column_keys[target_weighted_field] = "u9.column_translation_weighted.target"
    w.writerow({field: i18n.t(column_keys[field], target_name=i18n.t("lang." + target_lang))
                if field in column_keys else field for field in fields})
    for row in rows:
        w.writerow({field: ui_status.display_status(value) if field == "状態" else value
                    for field, value in row.items()})
    return buf.getvalue()


def relation_report_markdown(report: dict, title: str = None, *, target_lang: str = "japanese") -> str:
    target_match_field, target_weighted_field, target_mod_field = _relation_report_target_fields(target_lang=target_lang)
    title = i18n.t("u9.report_title") if title is None else title
    def cell(v):
        return str(v).replace("|", "／").replace("\n", " ")
    rows = report.get("rows") or []
    flagged = [r for r in rows if r.get("要確認")]
    out = [f"# {title}", "",
           i18n.t('u9.report_weight_explanation'), "",
           i18n.t('u9.report_summary', mod_count=len(rows), linked_count=sum(1 for r in rows if r.get('紐付け先')), review_count=len(flagged)), "",
           i18n.t('u9.report_flag_explanation.target', threshold_percent=RELATION_REPORT_LOW_COVERAGE*100, target_name=i18n.t("lang." + target_lang)), "",
           i18n.t('u9.report_source_heading'), "",
           i18n.t('u9.report_source_columns.target', target_name=i18n.t("lang." + target_lang)),
           "|---|---|---|---|---|---|---|---|---:|---:|---:|"]
    for r in rows:
        out.append("| " + " | ".join(cell(ui_status.display_status(r.get(k, "")) if k == "状態" else r.get(k, "")) for k in (
            "要確認", "ゲーム", "元Mod", "元Modの保管場所", "状態", "紐付け先", "紐付け先の保管場所",
            "種別", "点数", "重み付き一致率（元Mod側）", target_weighted_field)) + " |")
    out += ["", i18n.t('u9.report_translation_heading.target', target_name=i18n.t("lang." + target_lang)), "",
            i18n.t('u9.report_translation_columns.target', target_name=i18n.t("lang." + target_lang)), "|---|---|---:|---|"]
    for t in report.get("by_translation") or []:
        out.append("| " + " | ".join(cell(t.get(k, "")) for k in (target_mod_field, "保管場所", "元Modの数", "元Mod")) + " |")
    if flagged:
        out += ["", i18n.t('u9.report_review_heading'), ""]
        for r in flagged:
            out += [f"### {cell(r['元Mod'])} → {cell(r['紐付け先'])}",
                    i18n.t('u9.report_review_line', review_reason=r['要確認']),
                    i18n.t('u9.report_evidence_line', evidence=r.get('根拠') or i18n.t('u9.no_record')),
                    i18n.t('u9.report_source_path', source_path=r['元Modの場所']),
                    i18n.t('u9.report_target_path', target_path=r['紐付け先の場所']), ""]
    return "\n".join(out) + "\n"
