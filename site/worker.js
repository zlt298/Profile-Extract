"use strict";
// Runs Pyodide (Python compiled to WebAssembly) off the main thread, so the page stays
// responsive while a drawing is parsed. Messages: {id, method, args} -> {id, result|error}.

const PYODIDE_VERSION = "0.29.5";
const PYODIDE_URL = `https://cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`;
const EZDXF_WHEEL = "wheels/ezdxf-1.4.5-py3-none-any.whl";
// Packages ezdxf needs; all of them ship with Pyodide.
const PACKAGES = ["numpy", "pyparsing", "typing-extensions", "fonttools", "pillow"];
const PY_FILES = [
  "dokuwap/__init__.py", "dokuwap/geom.py", "dokuwap/drawing.py", "dokuwap/topology.py",
  "dokuwap/profile.py", "dokuwap/export.py", "dokuwap/session.py", "dokuwap/render.py",
  "webapi.py",
];
// The browser's Python has no system fonts: this one (Noto Sans JP, JIS X 0208 subset)
// draws all text in the drawing, including Japanese. Without it text is hidden.
const FONT = "fonts/NotoSansJP-Regular-JIS.ttf";
const VERSION = self.location.search.slice(1); // cache-buster from the page, e.g. "v=3"

importScripts(PYODIDE_URL + "pyodide.js");

const progress = (text) => self.postMessage({ progress: text });

async function boot() {
  const q = VERSION ? "?" + VERSION : "";
  const font = fetch(FONT + q).then((r) => (r.ok ? r.arrayBuffer() : null)).catch(() => null);
  progress("Loading Python runtime…");
  const py = await loadPyodide({ indexURL: PYODIDE_URL });
  progress("Loading DXF library…");
  const base = new URL(".", self.location.href).href;
  await py.loadPackage([...PACKAGES, base + EZDXF_WHEEL], { messageCallback: () => {} });
  progress("Loading profile extractor…");
  py.FS.mkdirTree("/app/dokuwap");
  py.FS.mkdirTree("/app/fonts");
  py.FS.mkdirTree("/tmp/dokuwap");
  await Promise.all(PY_FILES.map(async (f) => {
    const res = await fetch(`py/${f}${q}`);
    if (!res.ok) throw new Error(`Cannot load py/${f}: ${res.status}`);
    py.FS.writeFile("/app/" + f, await res.text());
  }));
  const fontData = await font;   // optional: without it, drawings show a simplified view
  if (fontData) py.FS.writeFile("/app/fonts/" + FONT.split("/").pop(), new Uint8Array(fontData));
  py.runPython("import sys; sys.path.insert(0, '/app'); import webapi; webapi.setup_fonts('/app/fonts')");
  return py;
}

const ready = boot();
ready.then(() => self.postMessage({ ready: true }),
  (err) => self.postMessage({ fatal: String(err && err.message || err) }));

let fileCounter = 0;

self.onmessage = async (evt) => {
  const { id, method, args } = evt.data;
  try {
    const py = await ready;
    const webapi = py.pyimport("webapi");
    let out;
    if (method === "open") {
      // args: {name, data: ArrayBuffer}. A fresh path each time so nothing is cached.
      const path = `/tmp/dokuwap/in${++fileCounter}.dxf`;
      py.FS.writeFile(path, new Uint8Array(args.data));
      try {
        out = webapi.call("open_file_json", JSON.stringify({ path, name: args.name }));
      } finally {
        try { py.FS.unlink(path); } catch (_) { /* already gone */ }
      }
    } else {
      out = webapi.call(method, JSON.stringify(args ?? null));
    }
    webapi.destroy();
    const data = JSON.parse(out);
    if (data && data.error) self.postMessage({ id, error: data.error });
    else self.postMessage({ id, result: data });
  } catch (err) {
    self.postMessage({ id, error: String(err && err.message || err) });
  }
};
