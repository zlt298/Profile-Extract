"""Usage: python tools/build_font.py "NotoSansJP[wght].ttf" site/fonts/NotoSansJP-Regular-JIS.ttf
(the variable font is ofl/notosansjp in github.com/google/fonts).

Build site/fonts/NotoSansJP-Regular-JIS.ttf: Noto Sans JP at weight 400, subset to
ASCII, Latin-1, Greek, common symbols and every character of JIS X 0208 (kana and
level 1 + 2 kanji), which covers the text in Japanese CAD drawings."""
import sys
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer
from fontTools import subset

src, dst = sys.argv[1], sys.argv[2]
chars = {chr(c) for c in range(0x20, 0x7F)} | {chr(c) for c in range(0xA0, 0x180)}
chars |= {chr(c) for c in range(0x370, 0x400)}          # Greek (φ, Ø-like symbols)
chars |= {chr(c) for c in range(0x2000, 0x2070)}        # punctuation
chars |= {chr(c) for c in range(0x2190, 0x2200)}        # arrows
chars |= {chr(c) for c in range(0x2200, 0x2300)}        # math operators
chars |= {chr(c) for c in range(0x2460, 0x24FF)}        # circled numbers
chars |= {chr(c) for c in range(0x25A0, 0x2600)}        # geometric shapes
chars |= {chr(c) for c in range(0x3000, 0x3100)}        # CJK punctuation, kana
chars |= {chr(c) for c in range(0xFF00, 0xFFF0)}        # full-width forms
for hi in range(0xA1, 0xFF):                            # all of JIS X 0208 via EUC-JP
    for lo in range(0xA1, 0xFF):
        try:
            chars.add(bytes([hi, lo]).decode("euc_jp"))
        except UnicodeDecodeError:
            pass
font = TTFont(src)
font = instancer.instantiateVariableFont(font, {"wght": 400})
opts = subset.Options()
opts.layout_features = []      # ezdxf draws plain glyph outlines; no OpenType layout needed
opts.hinting = False
opts.name_IDs = ["*"]
opts.notdef_outline = True
sub = subset.Subsetter(opts)
sub.populate(text="".join(chars))
sub.subset(font)
names = {1: "Noto Sans JP JIS", 2: "Regular", 4: "Noto Sans JP JIS Regular",
         6: "NotoSansJPJIS-Regular", 16: "Noto Sans JP JIS", 17: "Regular"}
for rec in font["name"].names:   # it is no longer the "Thin" default instance
    if rec.nameID in names:
        rec.string = names[rec.nameID]
font.save(dst)
print(len(chars), "characters")
