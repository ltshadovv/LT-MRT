"""Decide whether Google still shows a Maps review.

Google draws "This review is no longer available." in the browser, not in the
raw HTML, so a check opens the page and reads the visible text.

Supported inputs:
- https://www.google.com/maps/reviews/...
- https://share.google/... when it lands on a Maps reviews URL
- https://maps.app.goo.gl/... and other short links maps-review-check can expand
  into a Maps reviews URL
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Optional, Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

LIVE = "LIVE"
REMOVED = "REMOVED"
UNSUPPORTED = "UNSUPPORTED"
ERROR = "ERROR"

_REMOVED_RE = re.compile(
    r"(?:this\s+)?review\s+is\s+no\s+longer\s+available",
    re.IGNORECASE,
)
_LIVE_RE = re.compile(
    r"\b(?:an?\s+)?(?:\d+\s+)?(?:second|minute|hour|day|week|month|year)s?\s+ago\b"
    r"|\bjust now\b"
    r"|\b\d+(?:\.\d+)?\s+stars?\b",
    re.IGNORECASE,
)
_ASSET_SUFFIXES = (
    "gstatic.com",
    "googleapis.com",
    "googleusercontent.com",
    "ggpht.com",
)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/122.0.0.0 Safari/537.36"
)


@dataclass
class ReviewCheckResult:
    original_link: str
    status: str
    final_url: str = ""
    http_code: str = ""
    note: str = ""


@dataclass
class FetchedPage:
    final_url: str
    http_code: str
    text: str
    error: str = ""


class PageFetcher(Protocol):
    def fetch(self, url: str) -> FetchedPage: ...

    def close(self) -> None: ...


def _host(url: str) -> str:
    netloc = (urlsplit(url).netloc or "").lower()
    if "@" in netloc:
        netloc = netloc.rsplit("@", 1)[-1]
    host = netloc.split(":", 1)[0]
    if host.startswith("www."):
        host = host[4:]
    return host.rstrip(".")


def _is_share_host(host: str) -> bool:
    return host == "share.google" or host.endswith(".share.google")


def _is_google_host(host: str) -> bool:
    """google.com, maps.google.com, google.co.uk — not the share.google host."""
    if _is_share_host(host):
        return False
    labels = host.split(".")
    if "google" not in labels:
        return False
    return labels.index("google") < len(labels) - 1


def _host_allowed(host: str) -> bool:
    if _is_google_host(host) or _is_share_host(host):
        return True
    return any(host == suffix or host.endswith("." + suffix) for suffix in _ASSET_SUFFIXES)


def _request_allowed(url: str) -> bool:
    if url.startswith(("data:", "blob:", "about:")):
        return True
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        return False
    return _host_allowed(_host(url))


def _is_short_link(url: str) -> bool:
    """maps.app.goo.gl and the other short hosts maps-review-check expands."""
    from maps_review_check import detect_kind

    return detect_kind(url) == "short_link"


def is_supported_input(url: str) -> bool:
    parts = urlsplit((url or "").strip())
    if parts.scheme not in ("http", "https"):
        return False
    host = _host(url)
    if _is_short_link(url):
        return True
    if _is_share_host(host):
        return True
    if _is_google_host(host) and "/maps/reviews" in (parts.path or "").lower():
        return True
    return False


def with_english_hl(url: str) -> str:
    """Ask for English when the link has no hl=, so the removed sentence matches."""
    parts = urlsplit(url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    if any(key.lower() == "hl" for key, _ in query):
        return url
    query.append(("hl", "en-US"))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def classify_page(*, final_url: str, http_code: str, text: str) -> tuple[str, str]:
    """Map a rendered page to LIVE, REMOVED, UNSUPPORTED, or ERROR."""
    body = text or ""
    low = body.lower()
    url_l = (final_url or "").lower()
    code = (http_code or "").strip()

    blocked = (
        code in {"429", "503"}
        or "unusual traffic" in low
        or "/sorry/" in url_l
        or "before you continue" in low
    )
    if blocked:
        return ERROR, "blocked by Google (captcha/unusual traffic)"

    if code in {"404", "410"}:
        return REMOVED, "http 404/410"

    if code and code != "200":
        return ERROR, f"unexpected http {code}"

    if "/maps/reviews" not in url_l:
        return UNSUPPORTED, "final URL is not a Google Maps reviews page"

    if _REMOVED_RE.search(body):
        return REMOVED, "matched removed message"

    if _LIVE_RE.search(body):
        return LIVE, "place and review rendered"

    return ERROR, "review panel did not render"


def _launch_args() -> list[str]:
    args = ["--disable-dev-shm-usage"]
    if os.name == "posix":
        try:
            if os.geteuid() == 0:
                args.append("--no-sandbox")
        except AttributeError:
            pass
    return args


def _browser_missing(exc: BaseException) -> bool:
    msg = str(exc).lower()
    return "executable doesn't exist" in msg or "please run the following command" in msg


def _fetch_error(exc: BaseException) -> str:
    note = str(exc)
    if _browser_missing(exc) or "Chromium is not installed" in note:
        return "Chromium is not installed. Run: python -m playwright install chromium"
    return f"{type(exc).__name__}: {exc}"


class PlaywrightFetcher:
    """Open each review URL in Chromium and return the visible text."""

    def __init__(self, timeout_ms: int = 30000, settle_ms: int = 12000) -> None:
        self.timeout_ms = timeout_ms
        self.settle_ms = settle_ms
        self._playwright = None
        self._browser = None
        self._context = None

    def __enter__(self) -> "PlaywrightFetcher":
        self.start()
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def start(self) -> None:
        if self._browser is not None:
            return
        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()
        kwargs: dict = {"headless": True, "args": _launch_args()}
        executable = os.environ.get("LT_MRT_CHROMIUM", "").strip()
        if executable:
            kwargs["executable_path"] = executable
        try:
            self._browser = self._playwright.chromium.launch(**kwargs)
        except Exception as exc:
            self.close()
            if _browser_missing(exc):
                raise RuntimeError(
                    "Chromium is not installed. Run: python -m playwright install chromium"
                ) from exc
            raise
        self._context = self._browser.new_context(
            locale="en-US",
            user_agent=USER_AGENT,
            viewport={"width": 1280, "height": 900},
            extra_http_headers={"Accept-Language": "en-US,en;q=0.9"},
        )

    def close(self) -> None:
        for closer, method in (
            (self._context, "close"),
            (self._browser, "close"),
            (self._playwright, "stop"),
        ):
            if closer is None:
                continue
            try:
                getattr(closer, method)()
            except Exception:
                pass
        self._context = None
        self._browser = None
        self._playwright = None

    def fetch(self, url: str) -> FetchedPage:
        try:
            self.start()
        except Exception as exc:
            return FetchedPage(final_url="", http_code="", text="", error=_fetch_error(exc))

        assert self._context is not None
        page = self._context.new_page()
        try:
            page.route("**/*", self._route)
            response = page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
            try:
                page.wait_for_function(
                    """() => {
                        const t = ((document.body && document.body.innerText) || '').toLowerCase();
                        if (t.includes('no longer available')) return true;
                        if (/\\bago\\b/.test(t) || t.includes('just now')) return true;
                        if (t.includes('unusual traffic') || t.includes('before you continue')) return true;
                        if ((location.href || '').toLowerCase().includes('/sorry/')) return true;
                        return false;
                    }""",
                    timeout=self.settle_ms,
                )
            except Exception:
                pass
            text = ""
            try:
                text = page.locator("body").inner_text(timeout=5000)
            except Exception:
                text = ""
            code = ""
            if response is not None and response.status:
                code = str(response.status)
            return FetchedPage(final_url=page.url or url, http_code=code, text=text)
        except Exception as exc:
            note = str(exc)
            if _browser_missing(exc):
                note = "Chromium is not installed. Run: python -m playwright install chromium"
            else:
                note = f"{type(exc).__name__}: {exc}"
            final = ""
            try:
                final = page.url or ""
            except Exception:
                final = ""
            return FetchedPage(final_url=final, http_code="", text="", error=note)
        finally:
            try:
                page.close()
            except Exception:
                pass

    @staticmethod
    def _route(route) -> None:
        if _request_allowed(route.request.url):
            route.continue_()
        else:
            route.abort()


class GoogleMapsReviewChecker:
    def __init__(
        self,
        fetcher: Optional[PageFetcher] = None,
        timeout_ms: int = 30000,
        expander: Optional[object] = None,
    ) -> None:
        self._fetcher = fetcher
        self._timeout_ms = timeout_ms
        self._owns_fetcher = fetcher is None
        self._expander = expander
        self._owns_expander = expander is None

    def __enter__(self) -> "GoogleMapsReviewChecker":
        self._ensure_fetcher()
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_fetcher and self._fetcher is not None:
            self._fetcher.close()
            self._fetcher = None
        if self._owns_expander and self._expander is not None:
            closer = getattr(self._expander, "close", None)
            if closer is not None:
                closer()
            self._expander = None

    def _ensure_fetcher(self) -> PageFetcher:
        if self._fetcher is None:
            self._fetcher = PlaywrightFetcher(timeout_ms=self._timeout_ms)
            self._owns_fetcher = True
        return self._fetcher

    def _ensure_expander(self) -> object:
        if self._expander is None:
            from maps_review_check import ExpandURLClient

            self._expander = ExpandURLClient()
            self._owns_expander = True
        return self._expander

    def _expand_short_link(self, original: str) -> "str | ReviewCheckResult":
        """Turn a goo.gl link into a Maps reviews URL, or a finished result."""
        expanded = self._ensure_expander().expand(original)  # type: ignore[attr-defined]
        final = (getattr(expanded, "final_url", "") or "").strip()
        mrc_status = (getattr(expanded, "status", "") or "").upper()
        note = getattr(expanded, "note", "") or ""
        http_code = getattr(expanded, "http_code", "") or ""
        if final and "/maps/reviews" in final.lower():
            return final
        if mrc_status in {"ERROR", "NOT_FOUND", "UNKNOWN"} or not final:
            return ReviewCheckResult(
                original_link=original,
                status=ERROR,
                final_url=final,
                http_code=http_code,
                note=note or "short link could not be expanded",
            )
        return ReviewCheckResult(
            original_link=original,
            status=UNSUPPORTED,
            final_url=final,
            http_code=http_code,
            note=note or "short link did not resolve to a Google Maps reviews page",
        )

    def check(self, url: str) -> ReviewCheckResult:
        original = (url or "").strip()
        if not original:
            return ReviewCheckResult(original_link=original, status=ERROR, note="empty url")
        if not is_supported_input(original):
            host = _host(original) or "(none)"
            if urlsplit(original).scheme not in ("http", "https"):
                note = "unsupported url scheme"
            elif _is_google_host(host):
                note = "not a /maps/reviews URL"
            else:
                note = f"unsupported host: {host}"
            return ReviewCheckResult(original_link=original, status=UNSUPPORTED, note=note)

        target = original
        if _is_short_link(original):
            expanded = self._expand_short_link(original)
            if isinstance(expanded, ReviewCheckResult):
                return expanded
            target = expanded

        if _is_google_host(_host(target)):
            target = with_english_hl(target)

        fetched = self._ensure_fetcher().fetch(target)
        if fetched.error:
            return ReviewCheckResult(
                original_link=original,
                status=ERROR,
                final_url=fetched.final_url,
                http_code=fetched.http_code,
                note=fetched.error,
            )

        final_url = fetched.final_url or target
        if _is_share_host(_host(original)) and "/maps/reviews" in final_url.lower():
            if "hl=" not in final_url.lower():
                refetched = self._ensure_fetcher().fetch(with_english_hl(final_url))
                if not refetched.error:
                    fetched = refetched
                    final_url = fetched.final_url or final_url

        status, note = classify_page(
            final_url=final_url,
            http_code=fetched.http_code,
            text=fetched.text,
        )
        return ReviewCheckResult(
            original_link=original,
            status=status,
            final_url=final_url,
            http_code=fetched.http_code,
            note=note,
        )


def check_review(url: str) -> ReviewCheckResult:
    with GoogleMapsReviewChecker() as checker:
        return checker.check(url)
