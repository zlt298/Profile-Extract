# Profile Extract

A browser version of the **dokuwap** turning profile extractor. Open a DXF drawing, click the part, and download its turning profile as `[name]-profile.dxf`. It works the same way as the desktop tool, but without the CAM/G-code module.

It runs as a static page on GitHub Pages. The extraction is dokuwap's own Python code, run in the browser with [Pyodide](https://pyodide.org) (Python compiled to WebAssembly). **Drawings are never uploaded**: the file is read and processed on the user's computer.

## Using it

1. Open the GitHub Pages URL. The first visit downloads about 20 MB (the Python runtime and a Japanese font); later visits load it from the browser cache.
2. Click **Open DXF…**, or drop a `.dxf` file on the page.
3. Click inside the part. The modes, keys and markers are the same as the desktop tool's: **Region**, **Edge**, **Manual**, **Axis** and **Ignore**, **Tab** for the next interpretation, **X** to flip, **Ctrl+Z** to undo.
4. Click **Save profile** (or press **Enter**). `[name]-profile.dxf` is saved to the browser's download folder.

The output follows dokuwap's convention:
- the profile is on layer `PROFILE`;
- the axis is on y = 0;
- the largest diameter faces left;
- the rightmost point is at x = 0.

**Differences from the desktop tool**
- **DXF only.** DWG needs AutoCAD to convert it, so save the drawing as DXF first.
- **One drawing at a time.** There is no CSV list or export-folder setting; profiles go to the browser's downloads.
- **Settings don't persist.** Detection settings apply to the open drawing only.
- **No CAM/G-code.**

## Layout

| Path | What it is |
|---|---|
| `site/index.html`, `site/app.js`, `site/style.css` | The extractor page. Adapted from dokuwap's `static/` files: server calls go to the worker, and saving downloads the file. |
| `site/web.css` | Styles added for the browser version (start screen, loading indicator, narrow screens). |
| `site/worker.js` | Web Worker that starts Pyodide, loads ezdxf and the Python code, and answers the page's calls. |
| `site/py/webapi.py` | Replaces dokuwap's Flask routes (`state`, `pick`, `preview`, `save`, …) with plain functions. |
| `site/py/dokuwap/` | dokuwap's extraction core (`geom`, `drawing`, `topology`, `profile`, `export`, `session`, `render`), forked from the dokuwap commit in `SOURCE` and maintained here. See *Changes from dokuwap*. |
| `site/wheels/` | The ezdxf 1.4.5 wheel (MIT licence). Its other dependencies ship with Pyodide. |
| `site/fonts/` | Noto Sans JP, subset to JIS X 0208 (SIL Open Font License, `OFL.txt`). The browser has no system fonts, so ezdxf uses this one for all text in a drawing, including the SHX fonts. Without it, text and dimensions would be hidden. |
| `tools/build_font.py` | Rebuilds that font from the Noto Sans JP variable font. |
| `tests/test_centerline_outline.py` | Synthetic drawings for the centre-line outline rule. |
| `tests/test_webapi.py` | Runs `webapi.py` against dokuwap's sample drawings and compares the output with the reference profiles. |

Pyodide 0.29.5 is loaded from the jsDelivr CDN (see `site/worker.js`).

## Changes from dokuwap

The extraction code started as a copy of dokuwap and is now maintained in this repository.

- **Outline drawn in a centre-line linetype.** dokuwap ignores every centre-line element, so outline drawn with the CENTER linetype still active leaves a hole in the profile. Here, a chain of centre-line elements counts as outline when both of its free ends land exactly (within 0.01 mm) on ends of ordinary outline elements. Real centre lines cross the part or stop in empty space, so they don't match.
  - A horizontal line on the rotation axis is never used: it is the axis.
  - Elements used this way are drawn dash-dot in the selection, and the side panel says how many the profile uses.
  - **Detection settings → Use outline drawn in centre-line linetype** turns it off.

## Testing

`tests/test_centerline_outline.py` needs no drawings. `tests/test_webapi.py` uses the sample drawings in the private dokuwap repository: it looks for a dokuwap checkout at `../dokuwap` or at `$DOKUWAP_DIR`, and skips when there is none.

```bash
pip install "ezdxf>=1.3,<2" Pillow pytest
```

```bash
python -m pytest tests
```

To try the page locally, serve `site/` and open http://localhost:8000:

```bash
python -m http.server 8000 --directory site
```

## Publishing

`.github/workflows/pages.yml` deploys `site/` on every push to `main` that changes it. Enable it once:
1. Open the repository's **Settings → Pages**.
2. Under **Source**, choose **GitHub Actions**.
