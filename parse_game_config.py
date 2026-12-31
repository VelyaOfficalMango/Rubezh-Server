#!/usr/bin/env python3
"""
parse_game_config.py — парсит игровую конфигурацию из оригинального rubezh-io HTML.

Извлекает JS-объекты-литералы (WEAPONS, KNIVES, STORM_PHASES, броню, карты Fun-серверов,
имена/цвета ботов, метки предметов) и сохраняет их как JSON, который загружает
Python-сервер. Это гарантирует, что онлайн-сервер использует ровно те же
характеристики, что и оригинальная игра.

Использование:
    python3 tools/parse_game_config.py [путь/к/rubezh-io.html] [-o server/rubezh/data/game_config.json]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# Какой объект откуда брать: имя переменной -> комментарий (для лога)
TARGETS = [
    "WEAPONS",
    "ITEM_LABELS",
    "AMMO_COLORS",
    "BASE_AMMO_CAP",
    "PACK_AMMO_MULT",
    "PACK_MED_CAP",
    "VEST_REDUCTION",
    "HELMET_REDUCTION",
    "STORM_PHASES",
    "BOT_NAMES",
    "BOT_COLORS",
    "KNIVES",
    "FUN_THEMES",
    "FUN_MAPS",
    "MODE_OPTIONS",
]


class JSLexer:
    """Мини-лексер JS-литералов: строки, числа, идентификаторы, пунктуация.

    Поддерживает ссылки на уже разобранные переменные (`FUN_THEMES.mirage`) —
    они берутся из таблицы символов `symbols`.
    """

    def __init__(self, src: str, symbols: dict | None = None):
        self.src = src
        self.i = 0
        self.n = len(src)
        self.symbols = symbols if symbols is not None else {}

    def error(self, msg: str):
        line = self.src.count("\n", 0, self.i) + 1
        snippet = self.src[max(0, self.i - 40) : self.i + 40].replace("\n", " ")
        raise ValueError(f"{msg} (строка {line}): …{snippet}…")

    def skip_ws(self):
        while self.i < self.n and self.src[self.i] in " \t\r\n":
            self.i += 1

    def peek(self) -> str:
        return self.src[self.i] if self.i < self.n else ""

    def expect(self, ch: str):
        self.skip_ws()
        if self.peek() != ch:
            self.error(f"ожидался {ch!r}")
        self.i += 1

    # ---------- значения ----------

    def parse_value(self):
        self.skip_ws()
        c = self.peek()
        if c == "{":
            return self.parse_object()
        if c == "[":
            return self.parse_array()
        if c in "\"'":
            return self.parse_string()
        if c.isdigit() or c in "+-.":
            return self.parse_number()
        return self.parse_ident()

    def parse_object(self):
        self.expect("{")
        obj = {}
        self.skip_ws()
        if self.peek() == "}":
            self.i += 1
            return obj
        while True:
            self.skip_ws()
            # ключ: строка, число или идентификатор
            c = self.peek()
            if c in "\"'":
                key = self.parse_string()
            elif c.isdigit() or c in "+-.":
                key = self.parse_number()
                key = str(int(key)) if isinstance(key, float) and key.is_integer() else str(key)
            else:
                key = self.parse_ident_raw()
            self.expect(":")
            obj[key] = self.parse_value()
            self.skip_ws()
            c = self.peek()
            if c == ",":
                self.i += 1
                continue
            if c == "}":
                self.i += 1
                return obj
            self.error("ожидалась , или } в объекте")

    def parse_array(self):
        self.expect("[")
        arr = []
        self.skip_ws()
        if self.peek() == "]":
            self.i += 1
            return arr
        while True:
            # @__PURE__ (...) аннотации и комментарии не встречаются в данных,
            # но пустые элементы массива пропускаем
            self.skip_ws()
            if self.peek() == "]":
                self.i += 1
                return arr
            arr.append(self.parse_value())
            self.skip_ws()
            c = self.peek()
            if c == ",":
                self.i += 1
                continue
            if c == "]":
                self.i += 1
                return arr
            self.error("ожидалась , или ] в массиве")

    def parse_string(self) -> str:
        quote = self.src[self.i]
        self.i += 1
        out = []
        while self.i < self.n:
            ch = self.src[self.i]
            if ch == "\\":
                nxt = self.src[self.i + 1]
                esc = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "0": "\0"}
                if nxt in esc:
                    out.append(esc[nxt])
                    self.i += 2
                elif nxt == "u":
                    out.append(chr(int(self.src[self.i + 2 : self.i + 6], 16)))
                    self.i += 6
                elif nxt == "x":
                    out.append(chr(int(self.src[self.i + 2 : self.i + 4], 16)))
                    self.i += 4
                else:
                    out.append(nxt)
                    self.i += 2
            elif ch == quote:
                self.i += 1
                return "".join(out)
            else:
                out.append(ch)
                self.i += 1
        self.error("незакрытая строка")

    _num_re = re.compile(r"[+-]?(?:0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)")

    def parse_number(self):
        m = self._num_re.match(self.src, self.i)
        if not m:
            self.error("не удалось распознать число")
        tok = m.group(0)
        self.i = m.end()
        if re.fullmatch(r"[+-]?0[xX][0-9a-fA-F]+", tok):
            return int(tok, 16)
        if "." in tok or "e" in tok or "E" in tok:
            return float(tok)
        return int(tok)

    def parse_ident_raw(self) -> str:
        self.skip_ws()
        m = re.match(r"[A-Za-z_$][A-Za-z0-9_$]*", self.src[self.i :])
        if not m:
            self.error("ожидался идентификатор")
        self.i += m.end()
        return m.group(0)

    def parse_ident(self):
        v = self.parse_ident_raw()
        if v == "true":
            return True
        if v == "false":
            return False
        if v == "null" or v == "void":
            return None
        if v == "Infinity":
            return float("inf")
        # Ссылка на ранее разобранную переменную, возможно с member-доступом A.B
        if v in self.symbols:
            val = self.symbols[v]
            while True:
                save = self.i
                self.skip_ws()
                if self.peek() != ".":
                    self.i = save
                    break
                self.i += 1
                key = self.parse_ident_raw()
                if not isinstance(val, dict) or key not in val:
                    self.error(f"нет ключа {key!r} в {v}")
                val = val[key]
            return val
        self.error(f"неизвестный идентификатор {v!r} в данных")


def extract_var(src: str, name: str, lexer: JSLexer):
    """Находит `var NAME = <literal>;` и возвращает разобранное значение."""
    m = re.search(rf"(?:^|\n)\s*var {re.escape(name)} = ", src)
    if not m:
        raise ValueError(f"переменная {name} не найдена")
    lexer.i = m.end()
    return lexer.parse_value()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("html", help="путь к оригинальному rubezh-io HTML")
    ap.add_argument("-o", "--out", default=None, help="куда сохранить JSON")
    args = ap.parse_args()

    src = Path(args.html).read_text(encoding="utf-8")
    symbols: dict = {}
    lexer = JSLexer(src, symbols)
    result = {}
    errors = []
    for name in TARGETS:
        try:
            result[name] = extract_var(src, name, lexer)
            symbols[name] = result[name]
            size = json.dumps(result[name], ensure_ascii=False)
            print(f"  [ok] {name:18s} {len(size):>8} байт")
        except Exception as e:  # noqa: BLE001
            errors.append((name, str(e)))
            print(f"  [!!] {name}: {e}")

    if errors:
        print(f"\nОШИБКИ: {len(errors)}", file=sys.stderr)
        sys.exit(1)

    out = Path(args.out) if args.out else Path(__file__).resolve().parent / "game_config.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nСохранено: {out}")


if __name__ == "__main__":
    main()
