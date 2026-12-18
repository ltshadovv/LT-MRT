# LT MRT

**Maps Reviews Tester.** It answers one question: does Google still show this review, or does the page say it is gone?

It does not stop at “did the link resolve?”. It opens the page and reads what Google actually draws.

```text
.../maps/reviews/data=!4m8!...CIHM0ogKEICAgIDh5fH0eQ
    page text: This review is no longer available.
    → REMOVED

.../maps/reviews/@51.50...ChdDSUhNMG9nS0VJQ0FnSUNhNE51bi13RRAB
    place and review still render
    → LIVE
```

## Supported links

- `https://www.google.com/maps/reviews/...`
- `https://share.google/...` when the redirect lands on a Google Maps reviews URL
- `https://maps.app.goo.gl/...` (and other `goo.gl` short links). These are expanded with [maps-review-check](https://pypi.org/project/maps-review-check/) first. Only a destination that is a Maps reviews URL is then checked. A short link that opens a place page, or nothing, is not treated as `LIVE`.

Anything else is `UNSUPPORTED`. Links with no `hl=` are opened as `hl=en-US` so the English removed sentence can be read. A link that already sets `hl` is left alone.

## Statuses

| Status | Meaning |
| --- | --- |
| `LIVE` | The place and the review rendered. The removed sentence is not on the page. |
| `REMOVED` | The page says the review is no longer available, or Google returned HTTP 404/410. |
| `UNSUPPORTED` | The URL is not a Maps reviews link, a share link did not land on one, or a short link expanded to something that is not a review. |
| `ERROR` | Network failure, timeout, captcha / unusual traffic, or the review panel never rendered. |

A bare Maps shell with no review text is `ERROR`, not `LIVE`.

## Install

Python 3.10 or newer.

```bash
pip install lt-mrt
python -m playwright install chromium
```

`maps-review-check` is installed with LT MRT. It only resolves short links such as `maps.app.goo.gl`. The live-or-removed decision is still made by opening the page.

```bash
python -c "import lt_mrt; print(lt_mrt.__version__)"
```

## Usage

One URL:

```bash
lt-mrt --url "https://www.google.com/maps/reviews/@51.50,0,17z/data=!3m1!4b1!4m6!14m5!1m4!2m3!1sChdDSUhNMG9nS0VJQ0FnSUNhNE51bi13RRAB"
```

A text file, one URL per line. The CSV defaults to `<input>_results.csv` in the same folder.

```bash
lt-mrt links.txt
lt-mrt links.txt results.csv
```

Columns: `original_link`, `status`, `final_url`, `http_code`, `note`.

From Python:

```python
from lt_mrt import check_review

result = check_review("https://share.google/xxxx")
print(result.status, result.note)
```

Exit code for `--url` is `0` when the status is `LIVE` or `REMOVED`, and `2` otherwise.

## Caveats

- Google can change the sentence or the layout. The removed check looks for “This review is no longer available.” (also matched without the leading “This”).
- A live review is one that still shows a relative time (“5 years ago”, “just now”) or a star rating, and does not show the removed sentence.
- Captcha or “unusual traffic” comes back as `ERROR`. Slow down with `--pause` (default 0.4 seconds between links).
- To point at a Chromium you already have, set `LT_MRT_CHROMIUM` to the executable path.

## Publishing

No API token. PyPI trusted publishing uses GitHub Actions.

On [PyPI → Publishing](https://pypi.org/manage/account/publishing/), add a **pending** GitHub publisher:

| Field | Value |
| --- | --- |
| PyPI Project Name | `lt-mrt` |
| Owner | `LTshadovv` |
| Repository name | `lt-mrt` |
| Workflow name | `publish.yml` |
| Environment name | `pypi` |

The workflow file is `.github/workflows/publish.yml`. The form wants only the filename, `publish.yml`. Owner must be the GitHub user that owns the repo.

Then:

1. Create the empty GitHub repo `LTshadovv/lt-mrt` and push this folder.
2. In the repo: Settings → Environments → New environment → name it `pypi`.
3. Draft a GitHub Release and publish it (tag `v1.0.0`). That runs the workflow and creates the PyPI project.

A pending publisher does not reserve the name. Until the release succeeds, someone else can still take `lt-mrt`. After `1.0.0` is on PyPI it cannot be replaced; the next upload has to be `1.0.1` or higher.

