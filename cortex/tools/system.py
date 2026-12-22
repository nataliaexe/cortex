"""Tools de sistema. Volume, brilho, notificacao, clipboard, screenshot, open.

Todas usam binarios do sistema. X11 + PulseAudio + XFCE (ambiente alvo).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from cortex.governance.dry_run import DryRunPreview
from cortex.tools.base import BaseTool, ToolContext, ToolResult


def _run(argv: list[str], timeout: int = 10) -> tuple[int, str, str]:
    """Roda comando, retorna (rc, stdout, stderr)."""
    try:
        proc = subprocess.run(
            argv, capture_output=True, text=True, timeout=timeout, check=False
        )
        return proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError:
        return 127, "", f"comando nao encontrado: {argv[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout de {timeout}s"
    except OSError as e:
        return 1, "", f"erro: {e}"


def _which(name: str) -> str | None:
    return shutil.which(name)


# ------------------------------------------------------------------
# Volume (pactl)
# ------------------------------------------------------------------

class VolumeTool(BaseTool):
    name = "system.volume"
    description = (
        "Controla o volume do sistema. Acoes: get, set, up, down, mute, unmute, toggle_mute. "
        "Para set, use o parametro level (0-100). Para up/down, use step (padrao 5)."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["get", "set", "up", "down", "mute", "unmute", "toggle_mute"],
            },
            "level": {"type": "integer", "minimum": 0, "maximum": 150},
            "step": {"type": "integer", "default": 5},
        },
        "required": ["action"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        action = args.get("action")
        if _which("pactl") is None:
            return ToolResult(ok=False, error="pactl nao instalado")

        if action == "get":
            rc, out, err = _run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])
            if rc != 0:
                return ToolResult(ok=False, error=err)
            # pega o primeiro percentual
            import re
            m = re.search(r"(\d+)%", out)
            vol = m.group(1) if m else "?"
            return ToolResult(ok=True, output=f"volume atual: {vol}%")

        if action == "set":
            lvl = args.get("level")
            if lvl is None:
                return ToolResult(ok=False, error="parametro 'level' obrigatorio para action=set")
            rc, _, err = _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{lvl}%"])
            if rc != 0:
                return ToolResult(ok=False, error=err)
            return ToolResult(ok=True, output=f"volume definido para {lvl}%")

        if action in ("up", "down"):
            step = args.get("step", 5)
            sign = "+" if action == "up" else "-"
            rc, _, err = _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{sign}{step}%"])
            if rc != 0:
                return ToolResult(ok=False, error=err)
            return ToolResult(ok=True, output=f"volume {action} em {step}%")

        if action == "mute":
            rc, _, err = _run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1"])
            return ToolResult(ok=(rc == 0), output="mudo" if rc == 0 else "", error=err if rc != 0 else None)

        if action == "unmute":
            rc, _, err = _run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"])
            return ToolResult(ok=(rc == 0), output="som ativo" if rc == 0 else "", error=err if rc != 0 else None)

        if action == "toggle_mute":
            rc, _, err = _run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"])
            return ToolResult(ok=(rc == 0), output="mute alternado" if rc == 0 else "", error=err if rc != 0 else None)

        return ToolResult(ok=False, error=f"action desconhecida: {action}")


# ------------------------------------------------------------------
# Brilho (brightnessctl)
# ------------------------------------------------------------------

class BrightnessTool(BaseTool):
    name = "system.brightness"
    description = (
        "Controla o brilho da tela. Acoes: get, set, up, down. "
        "Para set, use level (0-100). Para up/down, use step (padrao 10)."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["get", "set", "up", "down"]},
            "level": {"type": "integer", "minimum": 1, "maximum": 100},
            "step": {"type": "integer", "default": 10},
        },
        "required": ["action"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        action = args.get("action")

        if _which("brightnessctl") is None:
            return ToolResult(ok=False, error="brightnessctl nao instalado")

        if action == "get":
            rc, out, err = _run(["brightnessctl", "get"])
            rc2, out2, _ = _run(["brightnessctl", "max"])
            if rc != 0:
                return ToolResult(ok=False, error=err)
            try:
                cur = int(out.strip())
                mx = int(out2.strip())
                pct = round(cur / mx * 100)
                return ToolResult(ok=True, output=f"brilho atual: {pct}%")
            except Exception:
                return ToolResult(ok=True, output=f"brilho atual: {out.strip()}")

        if action == "set":
            lvl = args.get("level")
            if lvl is None:
                return ToolResult(ok=False, error="parametro 'level' obrigatorio")
            rc, _, err = _run(["brightnessctl", "set", f"{lvl}%"])
            if rc != 0:
                return ToolResult(ok=False, error=err or "falha ao definir brilho (precisa de permissao?)")
            return ToolResult(ok=True, output=f"brilho definido para {lvl}%")

        if action in ("up", "down"):
            step = args.get("step", 10)
            op = "+" if action == "up" else "-"
            rc, _, err = _run(["brightnessctl", "set", f"{step}%{op}"])
            if rc != 0:
                return ToolResult(ok=False, error=err)
            return ToolResult(ok=True, output=f"brilho {action} em {step}%")

        return ToolResult(ok=False, error=f"action desconhecida: {action}")


# ------------------------------------------------------------------
# Notificacao (notify-send)
# ------------------------------------------------------------------

class NotifyTool(BaseTool):
    name = "system.notify"
    description = "Envia uma notificacao desktop. Parametros: title (obrigatorio), body (opcional), urgency (low|normal|critical)."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "body": {"type": "string"},
            "urgency": {"type": "string", "enum": ["low", "normal", "critical"]},
        },
        "required": ["title"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if _which("notify-send") is None:
            return ToolResult(ok=False, error="notify-send nao instalado (apt install libnotify-bin)")
        title = args.get("title", "Cortex")
        body = args.get("body", "")
        urgency = args.get("urgency", "normal")

        argv = ["notify-send", "-u", urgency, "-a", "Cortex", title]
        if body:
            argv.append(body)

        rc, _, err = _run(argv)
        if rc != 0:
            return ToolResult(ok=False, error=err)
        return ToolResult(ok=True, output=f"notificacao enviada: {title}")


# ------------------------------------------------------------------
# Abrir arquivo/URL (xdg-open)
# ------------------------------------------------------------------

class OpenTool(BaseTool):
    name = "system.open"
    description = "Abre uma URL ou arquivo com o aplicativo padrao do sistema. Parametro: target (URL ou path)."
    destructive = False
    schema = {
        "type": "object",
        "properties": {"target": {"type": "string"}},
        "required": ["target"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if _which("xdg-open") is None:
            return ToolResult(ok=False, error="xdg-open nao instalado")
        target = args.get("target", "").strip()
        if not target:
            return ToolResult(ok=False, error="target obrigatorio")

        # precisa de DISPLAY para funcionar
        if not os.environ.get("DISPLAY"):
            return ToolResult(ok=False, error="DISPLAY nao definido (ambiente sem GUI?)")

        rc, _, err = _run(["xdg-open", target], timeout=5)
        # xdg-open retorna rapido, o app abre em background
        return ToolResult(ok=(rc == 0), output=f"abrindo: {target}", error=err if rc != 0 else None)


# ------------------------------------------------------------------
# Clipboard (xclip)
# ------------------------------------------------------------------

class ClipboardTool(BaseTool):
    name = "system.clipboard"
    description = "Le ou escreve na area de transferencia. Acoes: get, set. Para set, use text."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["get", "set"]},
            "text": {"type": "string"},
        },
        "required": ["action"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if _which("xclip") is None:
            return ToolResult(ok=False, error="xclip nao instalado")
        action = args.get("action")

        if action == "get":
            rc, out, err = _run(["xclip", "-selection", "clipboard", "-o"])
            if rc != 0:
                return ToolResult(ok=False, error=err or "clipboard vazio")
            return ToolResult(ok=True, output=out.strip())

        if action == "set":
            text = args.get("text", "")
            try:
                proc = subprocess.run(
                    ["xclip", "-selection", "clipboard"],
                    input=text, text=True, timeout=5, check=False
                )
                if proc.returncode != 0:
                    return ToolResult(ok=False, error="falha ao escrever no clipboard")
                return ToolResult(ok=True, output=f"clipboard atualizado ({len(text)} chars)")
            except Exception as e:
                return ToolResult(ok=False, error=str(e))

        return ToolResult(ok=False, error=f"action desconhecida: {action}")


# ------------------------------------------------------------------
# Screenshot (scrot)
# ------------------------------------------------------------------

class ScreenshotTool(BaseTool):
    name = "system.screenshot"
    description = "Tira um screenshot da tela inteira e salva em ~/cortex/data/screenshots/. Opcional: nome customizado."
    destructive = False
    schema = {
        "type": "object",
        "properties": {"name": {"type": "string"}},
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if _which("scrot") is None:
            return ToolResult(ok=False, error="scrot nao instalado (apt install scrot)")

        outdir = Path.home() / "cortex" / "data" / "screenshots"
        outdir.mkdir(parents=True, exist_ok=True)

        name = args.get("name") or datetime.now().strftime("shot_%Y%m%d_%H%M%S")
        outfile = outdir / f"{name}.png"

        rc, _, err = _run(["scrot", "-z", str(outfile)])
        if rc != 0:
            return ToolResult(ok=False, error=err or "falha ao tirar screenshot")
        return ToolResult(ok=True, output=f"screenshot salvo: {outfile}", meta={"path": str(outfile)})

# ------------------------------------------------------------------
# Hora do sistema
# ------------------------------------------------------------------

class TimeNowTool(BaseTool):
    name = "system.time"
    description = "Retorna a data e hora atual do sistema."
    destructive = False
    schema = {"type": "object", "properties": {}}

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        from datetime import datetime
        now = datetime.now()
        weekday_pt = ["segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo"][now.weekday()]
        text = now.strftime(f"%A, %d/%m/%Y as %H:%M").replace(
            now.strftime("%A"), weekday_pt
        )
        # formata melhor
        date_str = now.strftime("%d/%m/%Y")
        time_str = now.strftime("%H:%M")
        return ToolResult(
            ok=True,
            output=f"agora: {weekday_pt}, {date_str} as {time_str}",
            meta={"iso": now.isoformat(), "date": date_str, "time": time_str, "weekday": weekday_pt},
        )

# ------------------------------------------------------------------
# Abrir aplicativos (por alias conhecido)
# ------------------------------------------------------------------

# mapeamento de alias amigavel -> binario ou .desktop file
APP_ALIASES: dict[str, str] = {
    # notas / editor de texto
    "notas": "mousepad",
    "nota": "mousepad",
    "bloco de notas": "mousepad",
    "editor de texto": "mousepad",
    "text editor": "mousepad",
    "notes": "mousepad",
    # editores / IDEs
    "vscode": "code",
    "vs code": "code",
    "code": "code",
    "vscodium": "codium",
    "sublime": "subl",
    "sublime text": "subl",
    "gedit": "gedit",
    "nano": "x-terminal-emulator -e nano",
    "vim": "x-terminal-emulator -e vim",
    "neovim": "x-terminal-emulator -e nvim",
    # navegadores
    "firefox": "firefox",
    "chrome": "google-chrome",
    "chromium": "chromium",
    "brave": "brave-browser",
    # terminal
    "terminal": "x-terminal-emulator",
    "konsole": "konsole",
    "gnome terminal": "gnome-terminal",
    "xfce terminal": "xfce4-terminal",
    # ferramentas
    "files": "thunar",
    "gerenciador de arquivos": "thunar",
    "explorer": "thunar",
    "calculadora": "galculator",
    "calculator": "galculator",
    "editor de texto": "mousepad",
    "text editor": "mousepad",
    # comuns
    "spotify": "spotify",
    "discord": "discord",
    "slack": "slack",
    "telegram": "telegram-desktop",
    "obsidian": "obsidian",
    # URLs especiais (abre no navegador padrao)
    "youtube": "https://youtube.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
}


class LaunchAppTool(BaseTool):
    name = "system.launch"
    description = (
        "Abre um aplicativo pelo nome. Exemplos: 'vscode', 'firefox', 'terminal', "
        "'calculadora', 'gerenciador de arquivos'. Tambem aceita URLs completas. "
        "Nao use system.open para apps do sistema, use system.launch."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "app": {"type": "string", "description": "nome do app ou URL"},
        },
        "required": ["app"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        app = args.get("app", "").strip().lower()
        if not app:
            return ToolResult(ok=False, error="app obrigatorio")

        # se for URL, delega pro xdg-open
        if app.startswith(("http://", "https://")):
            target = app
        else:
            # procura alias
            target = APP_ALIASES.get(app)
            if target is None:
                # se tem espaco, tenta procurar palavra por palavra
                for key, value in APP_ALIASES.items():
                    if key in app or app in key:
                        target = value
                        break

            if target is None:
                # fallback: tenta como binario direto (xdg-open resolve)
                target = app

        # para URLs: sempre xdg-open
        if target.startswith(("http://", "https://")):
            argv = ["xdg-open", target]
        else:
            # para apps: executa o binario direto (NAO usar xdg-open,
            # xdg-open interpreta o arg como URI e falha)
            if " " in target:
                # ex: "x-terminal-emulator -e nano"
                argv = target.split()
            else:
                # binario unico (ex: "code", "firefox")
                argv = [target]

            # valida que o binario existe antes de tentar executar
            from shutil import which
            if which(argv[0]) is None:
                return ToolResult(
                    ok=False,
                    error=f"nao encontrei o binario '{argv[0]}' no PATH. "
                          f"Verifique se '{app}' esta instalado ou use um nome conhecido "
                          f"(vscode, firefox, terminal, ...).",
                )

        try:
            subprocess.Popen(
                argv,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return ToolResult(
                ok=True,
                output=f"abrindo {app}",
                meta={"app": app, "target": target, "argv": argv},
            )
        except FileNotFoundError:
            return ToolResult(
                ok=False,
                error=f"nao encontrei como abrir '{app}'. tente um nome conhecido "
                      f"(vscode, firefox, terminal, ...) ou um binario do sistema.",
            )
        except Exception as e:
            return ToolResult(ok=False, error=f"erro ao abrir: {e}")


# ------------------------------------------------------------------
# xdotool: digitacao e teclas (apps nativos X11)
# ------------------------------------------------------------------

import time as _time

# mapeamento de nomes amigaveis para teclas do xdotool
KEY_ALIASES: dict[str, str] = {
    "enter": "Return",
    "return": "Return",
    "tab": "Tab",
    "esc": "Escape",
    "escape": "Escape",
    "backspace": "BackSpace",
    "delete": "Delete",
    "del": "Delete",
    "space": "space",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "home": "Home",
    "end": "End",
    "pageup": "Prior",
    "pagedown": "Next",
    "ctrl": "ctrl",
    "alt": "alt",
    "shift": "shift",
    "super": "super",
    "f1": "F1", "f2": "F2", "f3": "F3", "f4": "F4", "f5": "F5", "f6": "F6",
    "f7": "F7", "f8": "F8", "f9": "F9", "f10": "F10", "f11": "F11", "f12": "F12",
}


class TypeTextTool(BaseTool):
    name = "system.type_text"
    description = (
        "Digita texto na JANELA ATIVA DO SISTEMA (usa xdotool). "
        "USE ESTA TOOL para digitar em qualquer app nativo: bloco de notas, Mousepad, "
        "VS Code, terminal, navegador como app, etc. "
        "NAO use browser.type (nao existe mais) para isso. "
        "Antes de digitar, use system.focus_window para garantir que a janela certa esta ativa. "
        "Parametros: text (obrigatorio), delay_ms (opcional), window (titulo opcional)."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "delay_ms": {"type": "integer", "default": 20},
            "window": {"type": "string", "description": "titulo (substring) da janela alvo, opcional"},
        },
        "required": ["text"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if _which("xdotool") is None:
            return ToolResult(ok=False, error="xdotool nao instalado (apt install xdotool)")

        text = args.get("text", "")
        if not text:
            return ToolResult(ok=False, error="text obrigatorio")

        delay = int(args.get("delay_ms", 20))
        window = args.get("window")  # opcional: forcar foco numa janela antes

        # se window foi especificado, foca primeiro
        if window:
            try:
                # traduz alias
                aliases = {
                    "notas": "Mousepad", "nota": "Mousepad",
                    "bloco de notas": "Mousepad", "editor": "Mousepad",
                    "vscode": "Visual Studio Code", "vs code": "Visual Studio Code",
                    "firefox": "Firefox", "chrome": "Chromium", "chromium": "Chromium",
                }
                search_term = aliases.get(window.lower(), window)

                proc = subprocess.run(
                    ["xdotool", "search", "--onlyvisible", "--name", search_term],
                    capture_output=True, text=True, timeout=5,
                )
                if proc.returncode != 0 or not proc.stdout.strip():
                    return ToolResult(
                        ok=False,
                        error=f"nao encontrei janela '{window}' (busquei por '{search_term}'). "
                              f"Use system.list_windows para ver os titulos abertos.",
                    )

                wid = proc.stdout.strip().split("\n")[-1].strip()
                act = subprocess.run(
                    ["xdotool", "windowactivate", "--sync", wid],
                    capture_output=True, text=True, timeout=5, check=False,
                )
                if act.returncode != 0:
                    subprocess.run(["xdotool", "windowraise", wid], timeout=3, check=False)
                    subprocess.run(["xdotool", "windowfocus", wid], timeout=3, check=False)

                _time.sleep(0.5)

                # verifica se a janela ativa eh a que queremos
                active_proc = subprocess.run(
                    ["xdotool", "getactivewindow", "getwindowname"],
                    capture_output=True, text=True, timeout=3,
                )
                active_title = active_proc.stdout.strip() if active_proc.returncode == 0 else ""
                if search_term.lower() not in active_title.lower():
                    return ToolResult(
                        ok=False,
                        error=f"nao consegui focar '{window}'. janela ativa agora: '{active_title}'. "
                              f"texto NAO foi digitado para evitar digitar na janela errada.",
                    )
            except Exception as e:
                return ToolResult(ok=False, error=f"erro ao focar janela: {e}")

        try:
            proc = subprocess.run(
                ["xdotool", "type", "--clearmodifiers", "--delay", str(delay), "--", text],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode != 0:
                return ToolResult(ok=False, error=f"xdotool falhou: {proc.stderr[:200]}")
            return ToolResult(ok=True, output=f"digitado: {text[:80]} (janela: {window or 'ativa'})")
        except subprocess.TimeoutExpired:
            return ToolResult(ok=False, error="timeout ao digitar")
        except Exception as e:
            return ToolResult(ok=False, error=f"erro: {e}")


class PressKeyTool(BaseTool):
    name = "system.press_key"
    description = (
        "Aperta uma tecla ou combinacao. Ex: 'Enter', 'Escape', 'ctrl+s', 'ctrl+c', 'ctrl+v', 'alt+Tab'. "
        "Usa xdotool."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "key": {"type": "string", "description": "ex: 'Enter', 'ctrl+s', 'ctrl+shift+t'"},
            "repeat": {"type": "integer", "default": 1},
        },
        "required": ["key"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if _which("xdotool") is None:
            return ToolResult(ok=False, error="xdotool nao instalado")

        key = args.get("key", "").strip().lower()
        repeat = int(args.get("repeat", 1))

        if not key:
            return ToolResult(ok=False, error="key obrigatoria")

        # traduz alias
        parts = key.split("+")
        mapped_parts = []
        for p in parts:
            p = p.strip()
            mapped_parts.append(KEY_ALIASES.get(p, p))
        xdotool_key = "+".join(mapped_parts)

        try:
            argv = ["xdotool", "key", "--clearmodifiers"]
            if repeat > 1:
                argv.extend(["--repeat", str(repeat), "--delay", "50"])
            argv.append(xdotool_key)

            proc = subprocess.run(argv, capture_output=True, text=True, timeout=10)
            if proc.returncode != 0:
                return ToolResult(ok=False, error=f"xdotool falhou: {proc.stderr[:200]}")
            return ToolResult(ok=True, output=f"tecla: {xdotool_key}")
        except Exception as e:
            return ToolResult(ok=False, error=f"erro: {e}")


class WaitTool(BaseTool):
    name = "system.wait"
    description = "Espera N segundos. Util entre abrir um app e digitar."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "seconds": {"type": "number", "default": 1.0},
        },
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        seconds = float(args.get("seconds", 1.0))
        if seconds < 0 or seconds > 30:
            return ToolResult(ok=False, error="seconds deve estar entre 0 e 30")
        _time.sleep(seconds)
        return ToolResult(ok=True, output=f"esperei {seconds}s")


class ActiveWindowTool(BaseTool):
    name = "system.active_window"
    description = "Retorna o titulo da janela ativa no momento."
    destructive = False
    schema = {"type": "object", "properties": {}}

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if _which("xdotool") is None:
            return ToolResult(ok=False, error="xdotool nao instalado")
        try:
            proc = subprocess.run(
                ["xdotool", "getactivewindow", "getwindowname"],
                capture_output=True, text=True, timeout=5,
            )
            if proc.returncode != 0:
                return ToolResult(ok=False, error=proc.stderr[:200])
            return ToolResult(ok=True, output=proc.stdout.strip())
        except Exception as e:
            return ToolResult(ok=False, error=str(e))


class FocusWindowTool(BaseTool):
    name = "system.focus_window"
    description = (
        "Foca uma janela pelo titulo (substring). Ex: 'Firefox', 'Mousepad'. "
        "Util antes de digitar."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {"title": {"type": "string"}},
        "required": ["title"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if _which("xdotool") is None:
            return ToolResult(ok=False, error="xdotool nao instalado")
        title = args.get("title", "").strip()
        if not title:
            return ToolResult(ok=False, error="title obrigatorio")

        # se title for igual ao binario, traduz para um termo mais provavel
        # (ex: "notas" -> "Mousepad", "bloco de notas" -> "Mousepad")
        aliases = {
            "notas": "Mousepad",
            "nota": "Mousepad",
            "bloco de notas": "Mousepad",
            "editor": "Mousepad",
            "editor de texto": "Mousepad",
            "vscode": "Visual Studio Code",
            "vs code": "Visual Studio Code",
            "firefox": "Firefox",
            "chrome": "Chromium",
            "chromium": "Chromium",
            "terminal": "Terminal",
            "navegador": "Firefox",
        }
        search_term = aliases.get(title.lower(), title)

        try:
            # busca case-insensitive por substring
            proc = subprocess.run(
                ["xdotool", "search", "--onlyvisible", "--name", search_term],
                capture_output=True, text=True, timeout=5,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                return ToolResult(
                    ok=False,
                    error=f"nenhuma janela visivel contendo '{search_term}'. "
                          f"Use system.list_windows para ver os titulos disponiveis.",
                )

            wids = proc.stdout.strip().split("\n")
            # pega a ultima (geralmente mais recente)
            wid = wids[-1].strip()

            # tenta windowactivate com --sync
            act = subprocess.run(
                ["xdotool", "windowactivate", "--sync", wid],
                capture_output=True, text=True, timeout=5, check=False,
            )

            # se falhou, tenta windowraise + windowfocus
            if act.returncode != 0:
                subprocess.run(["xdotool", "windowraise", wid], timeout=3, check=False)
                subprocess.run(["xdotool", "windowfocus", wid], timeout=3, check=False)

            _time.sleep(0.3)

            # verifica se a janela realmente ficou ativa
            active_proc = subprocess.run(
                ["xdotool", "getactivewindow", "getwindowname"],
                capture_output=True, text=True, timeout=3,
            )
            active_title = active_proc.stdout.strip() if active_proc.returncode == 0 else "?"

            if search_term.lower() in active_title.lower():
                return ToolResult(
                    ok=True,
                    output=f"janela focada: {active_title}",
                    meta={"title": active_title, "wid": wid},
                )
            else:
                return ToolResult(
                    ok=False,
                    error=f"nao consegui focar. janela ativa atual: '{active_title}'. "
                          f"tente system.list_windows para ver os titulos.",
                    meta={"wid": wid, "active": active_title},
                )
        except Exception as e:
            return ToolResult(ok=False, error=str(e))


class ListWindowsTool(BaseTool):
    name = "system.list_windows"
    description = (
        "Lista todas as janelas abertas com seus titulos. "
        "Use ANTES de system.focus_window para descobrir o nome exato da janela."
    )
    destructive = False
    schema = {"type": "object", "properties": {}}

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if _which("xdotool") is None:
            return ToolResult(ok=False, error="xdotool nao instalado")
        try:
            proc = subprocess.run(
                ["xdotool", "search", "--onlyvisible", "--name", ""],
                capture_output=True, text=True, timeout=5,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                return ToolResult(ok=True, output="nenhuma janela visivel encontrada")

            wids = proc.stdout.strip().split("\n")
            lines = []
            active_wid = None
            try:
                active = subprocess.run(
                    ["xdotool", "getactivewindow"],
                    capture_output=True, text=True, timeout=3,
                )
                if active.returncode == 0:
                    active_wid = active.stdout.strip()
            except Exception:
                pass

            for wid in wids:
                wid = wid.strip()
                if not wid:
                    continue
                try:
                    name_proc = subprocess.run(
                        ["xdotool", "getwindowname", wid],
                        capture_output=True, text=True, timeout=3,
                    )
                    if name_proc.returncode != 0:
                        continue
                    title = name_proc.stdout.strip()
                    if not title:
                        continue
                    mark = " [ATIVA]" if wid == active_wid else ""
                    lines.append(f"  {title}{mark}")
                except Exception:
                    continue

            if not lines:
                return ToolResult(ok=True, output="nenhuma janela com titulo")

            return ToolResult(
                ok=True,
                output="janelas abertas:\n" + "\n".join(lines),
                meta={"count": len(lines)},
            )
        except Exception as e:
            return ToolResult(ok=False, error=str(e))
