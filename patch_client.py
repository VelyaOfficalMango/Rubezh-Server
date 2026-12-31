#!/usr/bin/env python3
"""
patch_client.py — включает онлайн-режим в клиенте rubezh-io.

Вставляет сетевой слой (tools/net_layer.js) и UI браузера серверов в client/index.html,
выполняет хирургические правки движка:
  1. update() → ветка netUpdate
  2. startGame() → онлайн-подключение по mode="online:<roomId>"
  3. returnToTitle()/destroy() → netCleanup
  4. onKeyDown → действия через сервер
  5. onMouseDown → клик-стрельба
  6. onWheel → смена слота через сервер
  7. emitHud → net-поля (пинг, режим)
  8. защита от рестарта мира при сетевых лагах
  9. JSX: модальный браузер серверов + кнопка «Паблики» + чип пинга
 10. CSS для новых элементов

Повторный запуск безопасен (idempotent): патченный файл не патчится дважды.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CLIENT = ROOT / "index.html"
NET_LAYER = ROOT / "net_layer.js"

MARKER = "RUBEZH-ONLINE-PATCH-V1"


def fail(msg: str):
    print(f"ОШИБКА: {msg}", file=sys.stderr)
    sys.exit(1)


def replace_once(html: str, old: str, new: str, name: str, *, must: bool = True) -> str:
    count = html.count(old)
    if count != 1:
        if not must and count == 0:
            print(f"  [--] {name}: якорь не найден (пропуск)")
            return html
        fail(f"{name}: якорь встречается {count} раз (ожидался 1):\n---\n{old[:200]}\n---")
    print(f"  [ok] {name}")
    return html.replace(old, new, 1)


def insert_before_once(html: str, anchor: str, insert: str, name: str, *, must: bool = True) -> str:
    count = html.count(anchor)
    if count != 1:
        if not must and count == 0:
            print(f"  [--] {name}: якорь не найден (пропуск)")
            return html
        fail(f"{name}: якорь встречается {count} раз (ожидался 1):\n---\n{anchor[:200]}\n---")
    print(f"  [ok] {name}")
    return html.replace(anchor, insert + anchor, 1)


def main():
    if not CLIENT.exists():
        fail(f"нет файла {CLIENT}")
    html = CLIENT.read_text(encoding="utf-8")
    if MARKER in html:
        print("Клиент уже содержит онлайн-патч — перезапускаю на чистой копии невозможна; выходим без изменений.")
        return

    net_layer = NET_LAYER.read_text(encoding="utf-8")
    if not net_layer.strip():
        fail("net_layer.js пуст")

    print(f"Патчу {CLIENT.name} ({len(html) // 1024} КБ)…")

    # 1. update() — ветка онлайн-цикла
    html = replace_once(
        html,
        "\tupdate(rawDt) {\n\t\tif (this.navDirty) {",
        "\tupdate(rawDt) {\n\t\tif (this.netActive) return this.netUpdate(rawDt);\n\t\tif (this.navDirty) {",
        "update() → netUpdate",
    )

    # 2. startGame — онлайн-режим (+ рестарт без mode переподключается к последней комнате)
    html = replace_once(
        html,
        "\tstartGame(diff, name, mode) {\n\t\tthis.sound.unlock();",
        "\tstartGame(diff, name, mode) {\n\t\t"
        "if (typeof mode === \"string\" && mode.startsWith(\"online:\")) {\n\t\t\t"
        "this.netStartOnline(mode.slice(7), name);\n\t\t\treturn;\n\t\t}\n\t\t"
        "if (mode === undefined && this.netLastRoom) {\n\t\t\t"
        "this.netStartOnline(this.netLastRoom, name);\n\t\t\treturn;\n\t\t}\n\t\t"
        "if (this.netActive) this.netCleanup();\n\t\tthis.sound.unlock();",
        "startGame() → онлайн",
    )

    # 3. returnToTitle — чистим сессию
    html = replace_once(
        html,
        "\treturnToTitle() {\n\t\tthis.phase = \"title\";",
        "\treturnToTitle() {\n\t\tthis.netCleanup();\n\t\tthis.phase = \"title\";",
        "returnToTitle() → netCleanup",
    )

    # 4. destroy — чистим сессию
    html = replace_once(
        html,
        "\tdestroy() {\n\t\tif (this.rafId !== null) cancelAnimationFrame(this.rafId);",
        "\tdestroy() {\n\t\tthis.netCleanup();\n\t\tif (this.rafId !== null) cancelAnimationFrame(this.rafId);",
        "destroy() → netCleanup",
    )

    # 5. onKeyDown — действия через сервер
    html = replace_once(
        html,
        "\t\t\tthis.keys.add(code);\n\t\t\tconst p = this.getPlayer();\n\t\t\tif (!p || !p.alive) return;",
        "\t\t\tthis.keys.add(code);\n\t\t\t"
        "if (this.netActive) {\n\t\t\t\tconst np = this.getPlayer();\n\t\t\t\t"
        "if (np && np.alive) this.netHandleKey(code);\n\t\t\t\treturn;\n\t\t\t}\n\t\t\t"
        "const p = this.getPlayer();\n\t\t\tif (!p || !p.alive) return;",
        "onKeyDown → онлайн-действия",
    )

    # 6. onMouseDown — клик = полуавто выстрел
    html = replace_once(
        html,
        "\t\t\tthis.mouseDown = true;\n\t\t\tthis.mouseJustPressed = true;\n\t\t};",
        "\t\t\tthis.mouseDown = true;\n\t\t\tthis.mouseJustPressed = true;\n\t\t\t"
        "if (this.netActive) this.netClick();\n\t\t};",
        "onMouseDown → клик",
    )

    # 7. onWheel — смена слота через сервер
    html = replace_once(
        html,
        "\t\t\tthis.switchSlot(p, available[nextIdx]);",
        "\t\t\tif (this.netActive) this.netWheel(e.deltaY);\n\t\t\telse this.switchSlot(p, available[nextIdx]);",
        "onWheel → смена слота",
    )

    # 8. emitHud — нет-поля
    html = replace_once(
        html,
        "\t\t\tengineError: this.engineError ?? null,",
        "\t\t\tengineError: this.engineError ?? null,\n\t\t\t"
        "netMode: Boolean(this.netActive),\n\t\t\tnetPing: this.netActive ? (NET && NET.rtt ? NET.rtt : 0) : 0,\n\t\t\t"
        "netPlayers: this.netActive && NET.roomInfo ? (NET.roomInfo.players ?? 0) : 0,",
        "emitHud → net-поля",
    )

    # 9. защита игрового цикла от перезапуска мира в онлайн-режиме
    html = replace_once(
        html,
        "\t\t\t    if (this.loopErrors >= 120 && this.phase === \"playing\" && !this.pendingOutcome) {",
        "\t\t\t    if (this.loopErrors >= 120 && this.phase === \"playing\" && !this.pendingOutcome && !this.netActive) {",
        "цикл → не рестартить мир онлайн",
    )

    # 10. сетевой слой перед блоком PUBLIC_SERVERS
    html = insert_before_once(
        html,
        "// ===== Server browser (\"Паблики\"): CS 1.6 style list =====",
        f"// {MARKER} — онлайн-слой Rubezh Online (FastAPI + WebSocket сервер)\n"
        + net_layer + "\n",
        "вставка сетевого слоя",
    )

    # 11. JSX: браузер серверов + кнопка «Паблики» + чип пинга
    jsx_addition = (
        "\t\t\tserversOpen && /* @__PURE__ */ import_jsx_runtime.jsx(NetServersBrowser, {\n"
        "\t\t\t\topen: serversOpen,\n"
        "\t\t\t\tonClose: () => setServersOpen(false),\n"
        "\t\t\t\tonConnect: handleConnect\n"
        "\t\t\t}),\n"
        "\t\t\thud.phase === \"title\" && /* @__PURE__ */ import_jsx_runtime.jsx(\"button\", {\n"
        "\t\t\t\ttype: \"button\",\n"
        "\t\t\t\t\"data-ui-control\": \"true\",\n"
        "\t\t\t\tonClick: () => {\n"
        "\t\t\t\t\tengineRef.current?.sound.unlock();\n"
        "\t\t\t\t\tsetServersOpen(true);\n"
        "\t\t\t\t},\n"
        "\t\t\t\tclassName: \"net-public-btn font-display fixed bottom-5 right-5 z-30 rounded-lg border-2 border-[#182010] bg-[#78a83e] px-6 py-3 text-base font-bold uppercase tracking-wide text-white shadow-xl hover:bg-[#84b846]\",\n"
        "\t\t\t\tchildren: \"Паблики · Онлайн\"\n"
        "\t\t\t}),\n"
        "\t\t\thud.netMode && (hud.phase === \"playing\" || hud.phase === \"paused\") && /* @__PURE__ */ import_jsx_runtime.jsxs(\"div\", {\n"
        "\t\t\t\tclassName: \"net-ping-chip\",\n"
        "\t\t\t\tchildren: [\n"
        "\t\t\t\t\t/* @__PURE__ */ import_jsx_runtime.jsx(IconSignal, { className: \"h-3.5 w-3.5\" }),\n"
        "\t\t\t\t\t/* @__PURE__ */ import_jsx_runtime.jsxs(\"span\", { children: [hud.netPing || 0, \" мс\"] })\n"
        "\t\t\t\t]\n"
        "\t\t\t}),\n"
        "\t\t\tconnecting && /* @__PURE__ */ import_jsx_runtime.jsx(\"div\", {\n"
        "\t\t\t\tclassName: \"sb-connect-overlay\","
    )
    # точный якорь — начало блока connecting
    anchor = "\t\t\tconnecting && /* @__PURE__ */ import_jsx_runtime.jsx(\"div\", {\n\t\t\t\tclassName: \"sb-connect-overlay\","
    count = html.count(anchor)
    if count == 1:
        html = html.replace(anchor, jsx_addition, 1)
        print("  [ok] JSX: браузер серверов + кнопка + чип пинга")
    else:
        # попробовать без табуляций (отступ может отличаться)
        alt_anchor = "connecting && /* @__PURE__ */ import_jsx_runtime.jsx(\"div\", {"
        if html.count(alt_anchor) == 1:
            idx = html.index(alt_anchor)
            # найти начало строки
            line_start = html.rfind("\n", 0, idx) + 1
            indent = html[line_start:idx]
            block = (
                f"{indent}serversOpen && /* @__PURE__ */ import_jsx_runtime.jsx(NetServersBrowser, {{\n"
                f"{indent}\topen: serversOpen,\n"
                f"{indent}\tonClose: () => setServersOpen(false),\n"
                f"{indent}\tonConnect: handleConnect\n"
                f"{indent}}}),\n"
                f"{indent}hud.phase === \"title\" && /* @__PURE__ */ import_jsx_runtime.jsx(\"button\", {{\n"
                f"{indent}\ttype: \"button\",\n"
                f"{indent}\t\"data-ui-control\": \"true\",\n"
                f"{indent}\tonClick: () => {{\n"
                f"{indent}\t\tengineRef.current?.sound.unlock();\n"
                f"{indent}\t\tsetServersOpen(true);\n"
                f"{indent}\t}},\n"
                f"{indent}\tclassName: \"net-public-btn font-display fixed bottom-5 right-5 z-30 rounded-lg border-2 border-[#182010] bg-[#78a83e] px-6 py-3 text-base font-bold uppercase tracking-wide text-white shadow-xl hover:bg-[#84b846]\",\n"
                f"{indent}\tchildren: \"Паблики · Онлайн\"\n"
                f"{indent}}}),\n"
                f"{indent}hud.netMode && (hud.phase === \"playing\" || hud.phase === \"paused\") && /* @__PURE__ */ import_jsx_runtime.jsxs(\"div\", {{\n"
                f"{indent}\tclassName: \"net-ping-chip\",\n"
                f"{indent}\tchildren: [\n"
                f"{indent}\t\t/* @__PURE__ */ import_jsx_runtime.jsx(IconSignal, {{ className: \"h-3.5 w-3.5\" }}),\n"
                f"{indent}\t\t/* @__PURE__ */ import_jsx_runtime.jsxs(\"span\", {{ children: [hud.netPing || 0, \" мс\"] }})\n"
                f"{indent}\t]\n"
                f"{indent}}}),\n"
            )
            html = html[:line_start] + block + html[line_start:]
            print("  [ok] JSX (через отступ) — вставлен")
        else:
            fail("JSX: якорь connecting-overlay не найден")

    # 12. CSS для новых элементов
    css = (
        "/* RUBEZH ONLINE: дополнения интерфейса */\n"
        ".net-public-btn {\n  cursor: pointer;\n  letter-spacing: .05em;\n}\n"
        ".net-ping-chip {\n  position: fixed;\n  top: 12px;\n  right: 14px;\n  z-index: 30;\n  display: flex;\n  align-items: center;\n  gap: 6px;\n  padding: 5px 10px;\n  border: 2px solid #1d2415;\n  border-radius: 8px;\n  background: rgba(26, 33, 19, .88);\n  color: #d6e8be;\n  font-family: 'JetBrains Mono', ui-monospace, monospace;\n  font-size: 12px;\n  font-weight: 700;\n  pointer-events: none;\n}\n"
        ".sb-table-wrap {\n  flex: 1;\n  overflow-y: auto;\n  padding: 10px 12px 4px;\n}\n"
        ".sb-load {\n  display: flex;\n  flex-direction: column;\n  align-items: center;\n  gap: 12px;\n  padding: 70px 0;\n  color: #c2ccba;\n  font-weight: 700;\n}\n"
        ".sb-map-sub {\n  color: #9aa78d;\n  font-size: 10px;\n  margin-top: 2px;\n}\n"
        ".sb-ico-lg { width: 24px; height: 24px; }\n"
    )
    html = insert_before_once(html, ".sb-overlay {", css, "CSS: нет-стили")

    CLIENT.write_text(html, encoding="utf-8")
    print(f"\nГотово: {CLIENT} ({len(html) // 1024} КБ) — онлайн-режим встроен.")


if __name__ == "__main__":
    main()
