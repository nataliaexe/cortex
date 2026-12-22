"""Tools de automacao de browser via Playwright (async).

Playwright Async API rodando numa thread dedicada com event loop proprio.
Isso evita conflito com o loop do CortexLoop.
"""

from __future__ import annotations

import asyncio
import threading
from concurrent.futures import Future
from pathlib import Path
from typing import Any, Callable, Coroutine
from urllib.parse import quote_plus

from cortex.tools.base import BaseTool, ToolContext, ToolResult
from cortex.utils.logging import get_logger

log = get_logger(__name__)


class BrowserThread:
    """Thread dedicada que roda o Playwright.

    O event loop da thread eh mantido vivo entre chamadas,
    garantindo que o browser nao feche entre operacoes.
    """

    _instance: "BrowserThread | None" = None
    _lock = threading.Lock()

    def __init__(self, headless: bool = True) -> None:
        self.headless = headless
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._playwright = None
        self._browser = None
        self._context = None
        self._page = None

    @classmethod
    def get(cls, headless: bool = True) -> "BrowserThread":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls(headless=headless)
                cls._instance._start()
            return cls._instance

    def _start(self) -> None:
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=10.0)

    def _run_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._init_browser())
        self._ready.set()
        self._loop.run_forever()

    async def _init_browser(self) -> None:
        from playwright.async_api import async_playwright
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=self.headless)
        self._context = await self._browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent=(
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
        )
        self._page = await self._context.new_page()
        log.info("browser_started_in_thread")

    def submit(self, coro: Coroutine) -> Future:
        """Submete uma corotina ao loop da thread e retorna Future sincrono."""
        if self._loop is None:
            raise RuntimeError("browser thread nao iniciada")
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    async def get_page(self):
        return self._page

    def close(self) -> None:
        if self._loop:
            try:
                fut = self.submit(self._shutdown())
                fut.result(timeout=5.0)
            except Exception:
                pass
            self._loop.call_soon_threadsafe(self._loop.stop)

    async def _shutdown(self) -> None:
        try:
            if self._browser:
                await self._browser.close()
            if self._playwright:
                await self._playwright.stop()
        except Exception:
            pass


def _run_in_browser_thread(async_fn: Callable, *args, **kwargs):
    """Executa uma corotina no thread do browser e espera o resultado.

    Uso: resultado = _run_in_browser_thread(page.goto, url)
    """
    bt = BrowserThread.get()
    loop = bt._loop
    if loop is None:
        raise RuntimeError("browser thread nao esta ativa")

    async def _wrapper():
        page = bt._page
        return await async_fn(page, *args, **kwargs)

    fut = asyncio.run_coroutine_threadsafe(_wrapper(), loop)
    return fut.result(timeout=60.0)


def _youtube_first_video_url(query: str) -> str | None:
    import subprocess
    try:
        result = subprocess.run(
            ["yt-dlp", f"ytsearch1:{query}", "--get-id", "--no-warnings", "--quiet"],
            capture_output=True, text=True, timeout=20,
        )
        if result.returncode == 0:
            video_id = result.stdout.strip().split("\n")[0]
            if video_id:
                return f"https://www.youtube.com/watch?v={video_id}"
    except FileNotFoundError:
        log.warning("yt_dlp_not_found")
    except Exception as e:
        log.warning("yt_dlp_failed", error=str(e))
    return None


# ------------------------------------------------------------------
# Tool runner (sincrono, mas usa o browser thread)
# ------------------------------------------------------------------

def _browser_goto(url: str) -> None:
    _run_in_browser_thread(lambda page, u: page.goto(u, wait_until="domcontentloaded", timeout=30000), url)


def _browser_title() -> str:
    return _run_in_browser_thread(lambda page: page.title())


def _browser_text() -> str:
    return _run_in_browser_thread(lambda page: page.evaluate("document.body.innerText"))


def _browser_html() -> str:
    return _run_in_browser_thread(lambda page: page.content())


def _browser_click_selector(selector: str) -> None:
    _run_in_browser_thread(lambda page, s: page.click(s, timeout=5000), selector)


def _browser_click_text(text: str) -> None:
    _run_in_browser_thread(lambda page, t: page.click(f"text={t}", timeout=5000), text)


def _browser_fill(selector: str | None, text: str) -> None:
    if selector:
        _run_in_browser_thread(lambda page, s, t: page.fill(s, t), selector, text)
    else:
        _run_in_browser_thread(lambda page, t: page.keyboard.type(t), text)


def _browser_press_enter() -> None:
    _run_in_browser_thread(lambda page: page.keyboard.press("Enter"))


def _browser_screenshot(path: str) -> None:
    _run_in_browser_thread(lambda page, p: page.screenshot(path=p, full_page=False), path)


def _browser_query_selector(selector: str):
    return _run_in_browser_thread(lambda page, s: page.query_selector(s), selector)


def _browser_eval(js: str):
    return _run_in_browser_thread(lambda page, code: page.evaluate(code), js)


# ------------------------------------------------------------------
# YouTube
# ------------------------------------------------------------------

class YouTubePlayTool(BaseTool):
    name = "browser.youtube_play"
    description = "Toca uma musica ou video no YouTube automaticamente."
    destructive = False
    schema = {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        query = args.get("query", "").strip()
        if not query:
            return ToolResult(ok=False, error="query obrigatoria")

        video_url = _youtube_first_video_url(query)

        if video_url:
            try:
                _browser_goto(video_url)
                import time
                time.sleep(2)
                # da play
                try:
                    _browser_eval("""
                        () => {
                            const v = document.querySelector('video');
                            if (v) { v.muted = false; v.play(); }
                        }
                    """)
                except Exception:
                    pass
                return ToolResult(
                    ok=True,
                    output=f"tocando: {query} ({video_url})",
                    meta={"query": query, "url": video_url, "method": "yt-dlp"},
                )
            except Exception as e:
                log.warning("youtube_play_failed", error=str(e))

        # fallback: busca
        try:
            search_url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
            _browser_goto(search_url)
            import time
            time.sleep(2)
            first = _browser_query_selector('a#video-title')
            if first is not None:
                _browser_click_selector('a#video-title')
                time.sleep(2)
                try:
                    _browser_eval("""
                        () => {
                            const v = document.querySelector('video');
                            if (v) { v.muted = false; v.play(); }
                        }
                    """)
                except Exception:
                    pass
                return ToolResult(
                    ok=True,
                    output=f"tocando: {query} (primeiro resultado)",
                    meta={"query": query, "method": "browser"},
                )
            return ToolResult(ok=False, error=f"nao encontrei resultado para '{query}'")
        except Exception as e:
            return ToolResult(ok=False, error=f"erro no browser: {type(e).__name__}: {e}")


# ------------------------------------------------------------------
# Abrir URL
# ------------------------------------------------------------------

class BrowserOpenTool(BaseTool):
    name = "browser.open"
    description = "Abre uma URL e retorna titulo e conteudo."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "url": {"type": "string"},
            "extract": {"type": "string", "enum": ["text", "html", "none"], "default": "text"},
        },
        "required": ["url"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        url = args.get("url", "").strip()
        if not url or not url.startswith(("http://", "https://")):
            return ToolResult(ok=False, error="URL http(s) obrigatoria")

        extract = args.get("extract", "text")

        try:
            _browser_goto(url)
            import time
            time.sleep(1)
            title = _browser_title()

            if extract == "none":
                return ToolResult(ok=True, output=f"aberto: {title}", meta={"title": title, "url": url})

            if extract == "html":
                content = _browser_html()
                return ToolResult(
                    ok=True,
                    output=f"titulo: {title}\n\n{content[:5000]}",
                    meta={"title": title, "url": url, "length": len(content)},
                )

            text = _browser_text()
            return ToolResult(
                ok=True,
                output=f"titulo: {title}\n\n{text[:8000]}",
                meta={"title": title, "url": url, "length": len(text)},
            )
        except Exception as e:
            return ToolResult(ok=False, error=f"erro: {type(e).__name__}: {e}")


# ------------------------------------------------------------------
# Busca
# ------------------------------------------------------------------

class BrowserSearchGoogleTool(BaseTool):
    name = "browser.search"
    description = "Faz busca no DuckDuckGo e retorna resultados."
    destructive = False
    schema = {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        query = args.get("query", "").strip()
        if not query:
            return ToolResult(ok=False, error="query obrigatoria")

        try:
            url = f"https://duckduckgo.com/?q={quote_plus(query)}"
            _browser_goto(url)
            import time
            time.sleep(1.5)

            results = _browser_eval("""
                () => {
                    const out = [];
                    document.querySelectorAll('article[data-testid="result"]').forEach((el, i) => {
                        if (i >= 5) return;
                        const titleEl = el.querySelector('h2 a, a[data-testid="result-title-a"]');
                        const snippetEl = el.querySelector('[data-result="snippet"]');
                        if (titleEl) {
                            out.push({
                                title: titleEl.innerText,
                                url: titleEl.href,
                                snippet: snippetEl ? snippetEl.innerText : '',
                            });
                        }
                    });
                    return out;
                }
            """)

            if not results:
                return ToolResult(ok=True, output=f"nenhum resultado extraido para '{query}'")

            lines = [f"resultados para '{query}':"]
            for i, r in enumerate(results, 1):
                lines.append(f"\n[{i}] {r['title']}")
                lines.append(f"    {r['url']}")
                if r.get('snippet'):
                    lines.append(f"    {r['snippet'][:200]}")

            return ToolResult(ok=True, output="\n".join(lines), meta={"count": len(results)})
        except Exception as e:
            return ToolResult(ok=False, error=f"erro: {type(e).__name__}: {e}")


# ------------------------------------------------------------------
# Click, type, screenshot
# ------------------------------------------------------------------

class BrowserClickTool(BaseTool):
    name = "browser.click"
    description = "Clica num elemento (selector CSS ou texto visivel)."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "selector": {"type": "string"},
            "text": {"type": "string"},
        },
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        selector = args.get("selector")
        text = args.get("text")
        if not selector and not text:
            return ToolResult(ok=False, error="precisa de 'selector' ou 'text'")
        try:
            if selector:
                _browser_click_selector(selector)
                return ToolResult(ok=True, output=f"clicado: {selector}")
            else:
                _browser_click_text(text)
                return ToolResult(ok=True, output=f"clicado em: {text}")
        except Exception as e:
            return ToolResult(ok=False, error=f"erro: {type(e).__name__}: {e}")


class BrowserTypeTool(BaseTool):
    name = "browser.type"
    description = "Digita texto."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "selector": {"type": "string"},
            "submit": {"type": "boolean", "default": False},
        },
        "required": ["text"],
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        text = args.get("text", "")
        selector = args.get("selector")
        submit = bool(args.get("submit", False))
        if not text:
            return ToolResult(ok=False, error="text obrigatorio")
        try:
            _browser_fill(selector, text)
            if submit:
                _browser_press_enter()
                import time
                time.sleep(1)
            return ToolResult(ok=True, output=f"digitado: {text[:50]}")
        except Exception as e:
            return ToolResult(ok=False, error=f"erro: {type(e).__name__}: {e}")


class BrowserScreenshotTool(BaseTool):
    name = "browser.screenshot"
    description = "Tira screenshot da pagina."
    destructive = False
    schema = {
        "type": "object",
        "properties": {"path": {"type": "string"}},
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        out_path = args.get("path")
        if not out_path:
            outdir = Path.home() / "cortex" / "data" / "screenshots"
            outdir.mkdir(parents=True, exist_ok=True)
            import time
            out_path = str(outdir / f"browser_{int(time.time())}.png")
        try:
            _browser_screenshot(out_path)
            return ToolResult(ok=True, output=f"screenshot: {out_path}", meta={"path": out_path})
        except Exception as e:
            return ToolResult(ok=False, error=f"erro: {e}")
