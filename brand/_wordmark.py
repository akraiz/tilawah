"""Shape تِلَاوَة with HarfBuzz and emit it as outlines.

A lockup must not depend on a font resolving. The previous file embedded
Estedad and used a live <text> element; it drew correctly in Chrome and the
reviewer's renderer showed missing-glyph boxes instead. Outlines remove the
question: the shaping and the vocalisation are resolved here, once, and the
production file carries geometry.
"""
import pathlib, uharfbuzz as hb
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.misc.transform import Transform

FONT = pathlib.Path(__file__).resolve().parent.parent/'app'/'fonts'/'ui'/'estedad-0.woff2'
NAME = "تِلَاوَة"

def outline(text=NAME, size=168.0):
    # HarfBuzz reads sfnt, not woff2, and silently shapes everything to
    # .notdef when handed compressed bytes. Decompress once, then both the
    # shaper and the glyph set work from the same binary.
    import io
    tt = TTFont(FONT)
    buf0 = io.BytesIO(); tt.flavor = None; tt.save(buf0)
    data = buf0.getvalue()
    face = hb.Face(data); font = hb.Font(face)
    upem = face.upem; font.scale = (upem, upem)
    hb.ot_font_set_funcs(font)
    buf = hb.Buffer(); buf.add_str(text)
    buf.direction = 'rtl'; buf.script = 'Arab'; buf.language = 'ar'
    hb.shape(font, buf, {"kern": True, "liga": True, "mark": True, "mkmk": True})

    glyphs = tt.getGlyphSet()
    order = tt.getGlyphOrder()
    k = size/upem
    pen_out, x, y = [], 0.0, 0.0
    missing = 0
    for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
        name = order[info.codepoint]
        if info.codepoint == 0: missing += 1
        spen = SVGPathPen(glyphs)
        # The y axis is flipped by -k, so the glyph's own y offset has to be
        # flipped with it. Adding it unflipped drove every mark the wrong way:
        # the two dots of the ت landed below the baseline, detached.
        tp = TransformPen(spen, Transform(k, 0, 0, -k,
                                          (x + pos.x_offset)*k,
                                          -(y + pos.y_offset)*k))
        glyphs[name].draw(tp)
        d = spen.getCommands()
        if d: pen_out.append(d)
        x += pos.x_advance; y += pos.y_advance
    return " ".join(pen_out), x*k, len(buf.glyph_infos), missing

if __name__ == '__main__':
    d, w, n, miss = outline()
    print(f"glyphs {n}, missing {miss}, advance {w:.1f}px, path {len(d)} chars")
    pathlib.Path('brand/_wordmark.json').write_text(
        __import__('json').dumps({'d': d, 'advance': w}))
