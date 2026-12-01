"""Playwright wrapper used by the manual executor: observe the page as text, act on it,
and keep every request inside the system under test."""
import re
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

# Numbers every visible interactive element and tags it with data-agent-ref, so an action
# can point at "ref 3" instead of a selector the model would have to invent.
OBSERVE_JS = """
() => {
  document.querySelectorAll('[data-agent-ref]').forEach((el) => el.removeAttribute('data-agent-ref'));
  const selector = 'a[href], button, input, select, textarea, [role="button"], [role="link"]';
  const elements = [];
  for (const el of document.querySelectorAll(selector)) {
    const box = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    const hidden = box.width === 0 || box.height === 0 || style.visibility === 'hidden' || style.display === 'none';
    if (hidden || el.disabled || el.type === 'hidden') continue;
    const ref = elements.length + 1;
    el.setAttribute('data-agent-ref', String(ref));
    const tag = el.tagName.toLowerCase();
    const label = el.labels && el.labels.length ? el.labels[0].innerText : '';
    const name = (el.getAttribute('aria-label') || label || el.innerText || el.placeholder || el.name || '')
      .trim().replace(/\\s+/g, ' ').slice(0, 80);
    const editable = tag === 'input' || tag === 'textarea';
    elements.push({
      ref,
      kind: tag === 'input' ? 'input:' + el.type : tag,
      name,
      // never echo what was typed into a password field back into a prompt
      value: editable && el.type !== 'password' ? el.value : null,
    });
  }
  return { elements, text: document.body.innerText.replace(/\\n\\s*\\n/g, '\\n').slice(0, 1500) };
}
"""

_PASSTHROUGH = ("data:", "blob:", "about:")
_ELEMENT = re.compile(r'^\[(\d+)\] (\S+) "(.*?)"', re.MULTILINE)


def is_allowed(url: str, allowed_hosts: Sequence[str]) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host:
        return False
    return any(host == allowed or host.endswith("." + allowed) for allowed in allowed_hosts)


def elements(observation: str) -> dict[int, dict]:
    """ref -> {kind, name} for every element listed in an observation."""
    return {int(ref): {"kind": kind, "name": name} for ref, kind, name in _ELEMENT.findall(observation)}


def ref_of(observation: str, name: str) -> int | None:
    """The ref of the element called `name`: exact match first, then substring."""
    listed = elements(observation)
    wanted = name.lower()
    for ref, element in listed.items():
        if element["name"].lower() == wanted:
            return ref
    for ref, element in listed.items():
        if wanted in element["name"].lower():
            return ref
    return None


class Browser:
    """Use as a context manager. Every request outside `allowed_hosts` is aborted."""

    def __init__(self, allowed_hosts: Sequence[str], headless: bool = True, timeout_ms: int = 5000,
                 video_dir: Path | None = None, slow_mo: int = 0):
        self.allowed_hosts = tuple(allowed_hosts)
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.video_dir = video_dir  # record the session as a video into this directory
        self.slow_mo = slow_mo  # milliseconds between actions, so a recording can be followed by eye
        self.video_path: Path | None = None  # set when the session closes
        self._blocked: list[str] = []

    def __enter__(self) -> "Browser":
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch(headless=self.headless, slow_mo=self.slow_mo)
        size = {"width": 1280, "height": 720}
        options = {"record_video_dir": str(self.video_dir), "record_video_size": size, "viewport": size}
        self._context = self._browser.new_context(**(options if self.video_dir else {}))
        self._context.route("**/*", self._guard)
        self.page = self._context.new_page()
        self.page.set_default_timeout(self.timeout_ms)
        return self

    def __exit__(self, *exc) -> None:
        try:
            self._context.close()  # the video file is complete only after the context is closed
            if self.video_dir and self.page.video:
                self.video_path = Path(self.page.video.path())
        finally:
            self._browser.close()
            self._playwright.stop()

    def _guard(self, route) -> None:
        url = route.request.url
        if url.startswith(_PASSTHROUGH) or is_allowed(url, self.allowed_hosts):
            route.continue_()
        else:
            self._blocked.append(urlparse(url).hostname or url)
            route.abort()

    def goto(self, url: str) -> None:
        if not is_allowed(url, self.allowed_hosts):
            raise ValueError(f"{url} is outside the allowed hosts {self.allowed_hosts}")
        self.page.goto(url, wait_until="domcontentloaded")

    def observe(self) -> str:
        """The URL, title, a numbered list of interactive elements and the visible text."""
        snapshot = self.page.evaluate(OBSERVE_JS)
        lines = [f"URL: {self.page.url}", f"Title: {self.page.title()}", "Elements:"]
        for el in snapshot["elements"]:
            value = "" if el["value"] is None else f' value="{el["value"]}"'
            lines.append(f'[{el["ref"]}] {el["kind"]} "{el["name"]}"{value}')
        if not snapshot["elements"]:
            lines.append("(none)")
        lines += ["Page text:", snapshot["text"]]
        return "\n".join(lines)

    def evidence(self) -> str:
        """What a reviewer needs to re-judge an expected result: where we are and what is shown."""
        return f"URL: {self.page.url}\nTitle: {self.page.title()}\nPage text:\n{self.page.inner_text('body')}"

    def execute(self, action: dict) -> str:
        """Run one action and return a short result. A failed action is a result, not an exception."""
        self._blocked.clear()
        before = self.page.url
        try:
            result = self._dispatch(action)
        except PlaywrightError as exc:
            return f"error: {str(exc).splitlines()[0]}"
        self.page.wait_for_timeout(150)  # let a navigation triggered by the action start
        try:
            self.page.wait_for_load_state("domcontentloaded")
        except PlaywrightError:
            pass
        on_allowed_page = self.page.url == "about:blank" or is_allowed(self.page.url, self.allowed_hosts)
        if self._blocked or not on_allowed_page:
            host = self._blocked[0] if self._blocked else urlparse(self.page.url).hostname
            if not on_allowed_page:
                self.page.goto(before, wait_until="domcontentloaded")
            return f"blocked: {host} is outside the system under test"
        return result

    def _dispatch(self, action: dict) -> str:
        kind = action["action"]
        if kind == "navigate":
            if not is_allowed(action["url"], self.allowed_hosts):
                return "blocked: the URL is outside the system under test"
            self.page.goto(action["url"], wait_until="domcontentloaded")
            return f"navigated to {self.page.url}"
        target = self.page.locator(f'[data-agent-ref="{action["ref"]}"]')
        if target.count() != 1:
            return f"error: no element with ref {action['ref']} on the current page"
        if kind == "click":
            target.click()
            return f"clicked ref {action['ref']}"
        if kind == "type":
            target.fill(action["text"])
            return f"typed into ref {action['ref']}"
        return f"error: {kind} cannot be executed"

    def screenshot(self, path: Path) -> None:
        self.page.screenshot(path=str(path))


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass


@contextmanager
def serve(directory: Path) -> Iterator[str]:
    """Serve the system under test on a free local port and yield its base URL."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(_QuietHandler, directory=str(directory)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
