"""HTML screen templates.

The DOM carries the ground truth: `data-gt` marks a picture, text or chrome region,
`data-layer` an opaque surface that hides whatever is below it, and `data-overlay`
anything drawn on top of a picture without hiding the picture's extent.
"""

import random
from dataclasses import dataclass, field
from html import escape

PHOTO_ORIGIN = "http://photos.test/"

WORDS = (
    "system window update report draft schedule meeting notes budget release index value "
    "garden harbour station market river winter morning signal channel folder archive "
    "review summary plan table figure result method the a of and to in for with on is was "
    "not but from that this later before under over between quiet bright early slow"
).split()
NAMES = ["Atlas", "Borealis", "Cedar", "Delta", "Ember", "Fjord", "Grove", "Harbor", "Iris", "Juno"]

SANS = [
    "-apple-system, BlinkMacSystemFont, sans-serif",
    "Helvetica, Arial, sans-serif",
    "Avenir Next, sans-serif",
    "Verdana, sans-serif",
    "Trebuchet MS, sans-serif",
]
SERIF = ["Georgia, serif", "Palatino, serif", "Times New Roman, serif", "Charter, serif"]
MONO = ["Menlo, monospace", "Monaco, monospace", "Courier New, monospace"]

THEMES = {
    "light": dict(
        bg="#f4f5f7",
        card="#ffffff",
        alt="#e8eaee",
        fg="#1c1e21",
        dim="#6b7280",
        line="#d5d8de",
        accent="#2563eb",
    ),
    "dark": dict(
        bg="#121316",
        card="#1c1e23",
        alt="#272a31",
        fg="#e6e7ea",
        dim="#9aa0aa",
        line="#343842",
        accent="#60a5fa",
    ),
}

DESKTOP_SIZES = [(1280, 800), (1440, 900), (1728, 1117), (1920, 1080), (1100, 760)]
PHONE_SIZES = [(390, 844), (430, 932), (800, 1000)]


@dataclass
class Ctx:
    rng: random.Random
    width: int
    height: int
    photos: list[str]
    no_pictures: bool = False
    used: list[str] = field(default_factory=list)

    def photo(self) -> str:
        left = [p for p in self.photos if p not in self.used] or self.photos
        name = self.rng.choice(left)
        self.used.append(name)
        return PHOTO_ORIGIN + name

    def chance(self, p: float) -> bool:
        return self.rng.random() < p

    def int(self, a: int, b: int) -> int:
        return self.rng.randint(a, b)

    def pic(self, w, h, radius=0, tags=(), style="", inner="", z=None, hard=True) -> str:
        """A picture `w` by `h` (CSS lengths or pixel numbers), or a flat block of the
        same size on a picture-free screen.
        """
        w, h = _length(w), _length(h)
        box = f"width:{w};height:{h};flex:none;border-radius:{radius}px;{style}"
        if self.no_pictures:
            return f'<div style="{box}background:var(--alt)">{inner}</div>'
        tags = list(tags)
        look = ""
        if hard and self.chance(0.08):
            tags.append("dark")
            look = f"filter:brightness({self.rng.uniform(0.1, 0.25):.2f});"
        elif hard and self.chance(0.08):
            tags.append("low_contrast")
            look = f"opacity:{self.rng.uniform(0.12, 0.3):.2f};"
        if radius and "circle" not in tags:
            tags.append("rounded")
        if inner:
            tags.append("text_over")
        layer = "" if z is None else f' data-layer="{z}"'
        common = f'data-gt="picture" data-tags="{",".join(tags)}"{layer}'
        url = self.photo()
        if not inner and self.chance(0.5):
            return f'<img {common} src="{url}" style="{box}object-fit:cover;display:block;{look}">'
        # The look is on a child so that captions over the picture keep their own.
        return (
            f'<div style="position:relative;{box}overflow:hidden">'
            f'<div {common} style="position:absolute;inset:0;border-radius:{radius}px;'
            f"background:url('{url}') center/cover;{look}\"></div>{inner}</div>"
        )

    def avatar(self, size: int) -> str:
        if not self.no_pictures and self.chance(0.7):
            return self.pic(size, size, radius=size // 2, tags=("avatar", "circle"), hard=False)
        colour = f"hsl({self.int(0, 359)} 55% 50%)"
        return (
            f'<div data-gt="chrome" style="width:{size}px;height:{size}px;flex:none;'
            f"border-radius:50%;background:{colour};color:#fff;display:grid;"
            f'place-items:center">{self.rng.choice(NAMES)[0]}</div>'
        )

    def words(self, a: int, b: int) -> str:
        return " ".join(self.rng.choice(WORDS) for _ in range(self.int(a, b)))

    def title(self, a=2, b=6) -> str:
        return escape(self.words(a, b).capitalize())

    def para(self, a=15, b=60) -> str:
        return f'<p data-gt="text">{self.title(a, b)}.</p>'

    def line(self, a=2, b=8, cls="") -> str:
        return f'<div data-gt="text" class="one {cls}">{self.title(a, b)}</div>'

    def button(self) -> str:
        return f'<span data-gt="chrome" class="btn">{self.title(1, 2)}</span>'

    def icons(self, n: int) -> str:
        shapes = ["50%", "4px", "0"]
        return "".join(
            f'<i class="icon" style="border-radius:{self.rng.choice(shapes)}"></i>'
            for _ in range(n)
        )

    def bar(self, cls="bar", layer=50) -> str:
        return (
            f'<div class="{cls} row" data-gt="chrome" data-layer="{layer}">{self.icons(3)}'
            f'<b class="grow">{self.title(1, 3)}</b>{self.button()}{self.icons(2)}</div>'
        )


def _length(value) -> str:
    return value if isinstance(value, str) else f"{value}px"


def chat(c: Ctx) -> str:
    narrow = c.width < 700
    rows = "".join(
        f'<div class="row item">{c.avatar(c.int(28, 48))}<div class="grow">'
        f"{c.line(1, 2, 'bold')}{c.line(3, 9, 'dim')}</div></div>"
        for _ in range(c.int(8, 16))
    )
    messages = []
    for _ in range(c.int(9, 16)):
        mine = c.chance(0.4)
        roll = c.rng.random()
        if roll < 0.2:
            body = c.pic(c.int(140, 340), c.int(100, 300), radius=c.rng.choice([0, 8, 16]))
        elif roll < 0.3:
            thumb = c.pic(64, 64, radius=6, tags=("thumbnail",)) if c.chance(0.6) else ""
            body = f'<div class="bubble row">{thumb}<div>{c.line(2, 5, "bold")}{c.para(6, 15)}</div></div>'
        elif roll < 0.36:
            body = f'<div class="quote">{c.line(1, 2, "bold")}{c.para(8, 24)}</div>'
        else:
            body = f'<div class="bubble{" mine" if mine else ""}">{c.para(3, 40)}</div>'
        side = "flex-end" if mine else "flex-start"
        messages.append(f'<div class="row msg" style="justify-content:{side}">{body}</div>')
    side = "" if narrow else f'<div class="side" data-gt="chrome">{rows}</div>'
    return (
        f'<div class="row full" style="align-items:stretch">{side}<div class="col grow">'
        f'{c.bar()}<div class="scroll"><div class="col end">{"".join(messages)}</div></div>'
        f"{c.bar('bar bottom')}</div></div>"
    )


def feed(c: Ctx) -> str:
    column = min(c.width - 24, c.int(440, 640))
    posts = []
    for _ in range(c.int(3, 5)):
        inner = column - 32
        roll = c.rng.random()
        if roll < 0.55:
            media = c.pic(inner, c.int(180, 420), radius=c.rng.choice([0, 12]))
        elif roll < 0.75:
            gap = c.rng.choice([0, 2, 6])
            half = (inner - gap) // 2
            tags = ("touching",) if gap == 0 else ()
            h = c.int(150, 300)
            media = (
                f'<div class="row" style="gap:{gap}px">{c.pic(half, h, tags=tags)}'
                f"{c.pic(half, h, tags=tags)}</div>"
            )
        else:
            media = ""
        posts.append(
            f'<div class="card" data-gt="chrome"><div class="row">{c.avatar(c.int(28, 44))}<div>'
            f"{c.line(1, 2, 'bold')}{c.line(2, 4, 'dim')}</div></div>{c.para(8, 50)}{media}"
            f'<div class="row">{c.button()}{c.button()}{c.button()}</div></div>'
        )
    aside = ""
    if c.width >= 1000:
        cards = "".join(
            f'<div class="card" data-gt="chrome">{c.line(2, 4, "bold")}{c.para(8, 20)}</div>'
            for _ in range(c.int(2, 4))
        )
        aside = f'<div class="col" style="width:260px">{cards}</div>'
    return (
        f'<div class="col full">{c.bar()}<div class="scroll"><div class="row" '
        f'style="justify-content:center;align-items:flex-start;margin-top:-{c.int(0, 320)}px">'
        f'<div class="col" style="width:{column}px">{"".join(posts)}</div>{aside}</div></div></div>'
    )


def gallery(c: Ctx) -> str:
    gap = c.rng.choice([0, 0, 4, 8, 16])
    radius = 0 if gap == 0 else c.rng.choice([0, 8, 16])
    cell = c.rng.choice([72, 110, 160, 220, 300])
    columns = max(2, (c.width - 32) // cell)
    size = (c.width - 32 - gap * (columns - 1)) // columns
    height = int(size * c.rng.choice([0.66, 1.0, 1.25]))
    tags = ["touching"] if gap == 0 else []
    if size < 100:
        tags.append("thumbnail")
    captioned = c.chance(0.4)
    cells = []
    for _ in range(columns * ((c.height - 80) // (height + gap) + 1)):
        caption = ""
        if captioned and size >= 100:
            caption = f'<div class="caption" data-overlay>{c.line(1, 3)}</div>'
        cells.append(c.pic(size, height, radius=radius, tags=tags, inner=caption))
    return (
        f'<div class="col full">{c.bar()}<div class="scroll" style="padding:16px">'
        f'<div style="display:grid;grid-template-columns:repeat({columns},{size}px);gap:{gap}px">'
        f"{''.join(cells)}</div></div></div>"
    )


def article(c: Ctx) -> str:
    width = min(c.width - 32, c.int(520, 760))
    blocks = [f'<h1 data-gt="text">{c.title(4, 9)}</h1>', c.line(3, 6, "dim")]
    if c.chance(0.7):
        blocks.append(c.pic(width, int(width * c.rng.uniform(0.35, 0.65))))
    for _ in range(c.int(4, 8)):
        roll = c.rng.random()
        if roll < 0.15:
            side = c.rng.choice(["left", "right"])
            float_pic = c.pic(
                c.int(120, 260), c.int(90, 200), style=f"float:{side};margin:4px 12px;"
            )
            blocks.append(f"<div>{float_pic}{c.para(50, 90)}</div>")
        elif roll < 0.3:
            blocks.append(f'<div class="quote">{c.para(10, 30)}</div>')
        elif roll < 0.4:
            code = "<br>".join(escape(c.words(2, 8)) for _ in range(c.int(3, 7)))
            blocks.append(f'<pre data-gt="text" class="card">{code}</pre>')
        else:
            blocks.append(c.para(25, 80))
    related = ""
    if c.width >= 1100:
        items = "".join(
            f'<div class="row item">{c.pic(c.int(48, 96), c.int(40, 72), tags=("thumbnail",))}'
            f'<div class="grow">{c.line(2, 5)}{c.line(1, 3, "dim")}</div></div>'
            for _ in range(c.int(3, 7))
        )
        related = f'<div style="width:280px">{items}</div>'
    return (
        f'<div class="col full">{c.bar()}<div class="scroll"><div class="row" '
        f'style="justify-content:center;align-items:flex-start;gap:32px;'
        f'margin-top:-{c.int(0, 260)}px"><div style="width:{width}px">{"".join(blocks)}</div>'
        f"{related}</div></div></div>"
    )


def _code(c: Ctx, lines: int, prompt: str = "") -> str:
    colours = ["var(--fg)", "var(--accent)", "#c2410c", "#15803d", "#9333ea", "var(--dim)"]
    out = []
    for number in range(1, lines + 1):
        spans = " ".join(
            f'<span style="color:{c.rng.choice(colours)}">{c.rng.choice(WORDS)}'
            f"{c.rng.choice(['', '', '()', ':', ' =', ',', '{', '}'])}</span>"
            for _ in range(c.int(0, 10))
        )
        lead = prompt if prompt else f'<span class="dim">{number:>3} </span>'
        out.append(
            f'<div data-gt="text" class="one" style="padding-left:{c.int(0, 5) * 16}px">{lead}{spans}</div>'
        )
    return "".join(out)


def editor(c: Ctx) -> str:
    tree = "".join(
        f'<div class="one" data-gt="text" style="padding-left:{c.int(0, 3) * 12}px">'
        f"{c.rng.choice(WORDS)}.{c.rng.choice(['rs', 'py', 'ts', 'md'])}</div>"
        for _ in range(c.int(15, 35))
    )
    tabs = "".join(c.button() for _ in range(c.int(2, 6)))
    main = f'<div class="mono">{_code(c, c.int(30, 70))}</div>'
    if not c.no_pictures and c.chance(0.2):
        preview = c.pic(c.int(200, 500), c.int(160, 400), hard=False)
        main = f'<div class="row" style="align-items:flex-start"><div class="grow mono" style="overflow:hidden">{_code(c, 40)}</div>{preview}</div>'
    return (
        f'<div class="row full" style="align-items:stretch"><div class="side mono" data-gt="chrome">{tree}</div>'
        f'<div class="col grow"><div class="bar row" data-gt="chrome">{tabs}</div>'
        f'<div class="scroll" style="padding:8px">{main}</div>{c.bar("bar bottom")}</div></div>'
    )


def terminal(c: Ctx) -> str:
    panes = []
    for _ in range(c.rng.choice([1, 1, 2, 3])):
        inline = ""
        if not c.no_pictures and c.chance(0.25):
            inline = c.pic(c.int(160, 420), c.int(100, 260), hard=False)
        panes.append(
            f'<div class="col grow pane">{_code(c, c.int(4, 20), "$ ")}{inline}'
            f"{_code(c, c.int(10, 50), '&nbsp;')}</div>"
        )
    return (
        f'<div class="col full">{c.bar()}<div class="row grow mono" style="align-items:stretch;min-height:0">'
        f"{''.join(panes)}</div></div>"
    )


def document(c: Ctx) -> str:
    width = min(c.width - 40, c.int(560, 820))
    blocks = [f'<h1 data-gt="text">{c.title(3, 7)}</h1>']
    for _ in range(c.int(4, 8)):
        roll = c.rng.random()
        if roll < 0.22:
            h = c.int(120, 320)
            blocks.append(c.pic(c.int(200, width - 112), h, style="margin:8px auto;"))
            blocks.append(c.line(3, 8, "dim"))
        elif roll < 0.35:
            cols = c.int(3, 6)
            cells = "".join(
                f'<div data-gt="text" class="cell one">{c.title(1, 2)}</div>'
                for _ in range(cols * c.int(3, 7))
            )
            blocks.append(
                f'<div style="display:grid;grid-template-columns:repeat({cols},1fr)">{cells}</div>'
            )
        else:
            blocks.append(c.para(30, 90))
    tools = f'<div class="bar row" data-gt="chrome" data-layer="50">{c.icons(c.int(10, 24))}</div>'
    return (
        f'<div class="col full">{c.bar()}{tools}<div class="scroll" style="background:var(--alt)">'
        f'<div style="width:{width}px;margin:{24 - c.int(0, 200)}px auto;padding:56px;'
        f'box-sizing:border-box;background:var(--card)">{"".join(blocks)}</div></div></div>'
    )


def settings(c: Ctx) -> str:
    items = "".join(
        f'<div class="row item"><i class="icon" style="background:hsl({c.int(0, 359)} 60% 55%)"></i>'
        f"{c.line(1, 2)}</div>"
        for _ in range(c.int(8, 18))
    )
    groups = []
    for _ in range(c.int(2, 5)):
        rows = "".join(
            f'<div class="row item rule"><div class="grow">{c.line(2, 4)}'
            f"{c.line(4, 9, 'dim') if c.chance(0.4) else ''}</div>"
            f"{c.rng.choice(['<span class=toggle></span>', c.button()])}</div>"
            for _ in range(c.int(2, 6))
        )
        groups.append(f'<div class="card" data-gt="chrome">{rows}</div>')
    if c.chance(0.35):
        thumbs = "".join(c.pic(96, 60, radius=6, tags=("thumbnail",)) for _ in range(c.int(3, 6)))
        groups.insert(1, f'<div class="card row" data-gt="chrome">{thumbs}</div>')
    head = f'<div class="row">{c.avatar(c.int(40, 80))}{c.line(1, 2, "bold")}</div>'
    return (
        f'<div class="row full" style="align-items:stretch"><div class="side" data-gt="chrome">{head}{items}</div>'
        f'<div class="col grow scroll" style="padding:24px"><h2 data-gt="text">{c.title(1, 2)}</h2>'
        f"{''.join(groups)}</div></div>"
    )


def video(c: Ctx) -> str:
    narrow = c.width < 1000
    width = c.width - 40 if narrow else int(c.width * c.rng.uniform(0.6, 0.72))
    height = min(int(width * 9 / 16), c.height - 220)
    subtitle = f'<div class="subtitle" data-overlay>{c.line(4, 9)}</div>' if c.chance(0.6) else ""
    controls = (
        f'<div class="controls row" data-overlay data-gt="chrome">{c.icons(3)}'
        f'<span class="progress grow"></span>{c.icons(3)}</div>'
    )
    player = c.pic(width, height, inner=subtitle + controls, tags=("video",))
    info = f'<h2 data-gt="text">{c.title(4, 9)}</h2><div class="row">{c.avatar(36)}{c.line(1, 2, "bold")}{c.button()}</div>{c.para(20, 60)}'
    aside = ""
    if not narrow:
        items = "".join(
            f'<div class="row item">{c.pic(150, 84, radius=c.rng.choice([0, 8]), tags=("thumbnail",))}'
            f'<div class="grow">{c.line(2, 5, "bold")}{c.line(1, 3, "dim")}</div></div>'
            for _ in range(c.int(5, 10))
        )
        aside = f'<div class="col grow" style="overflow:hidden">{items}</div>'
    return (
        f'<div class="col full">{c.bar()}<div class="scroll"><div class="row" style="align-items:flex-start;padding:16px">'
        f'<div style="width:{width}px">{player}{info}</div>{aside}</div></div></div>'
    )


def landing(c: Ctx) -> str:
    """A picture as the page background, with cards and bare text on top."""
    background = c.pic("100vw", "100vh", tags=("background",), style="position:fixed;left:0;top:0;")
    cards = "".join(
        f'<div class="card" data-gt="chrome" data-layer="1" style="width:{c.int(200, 320)}px">'
        f"{c.line(1, 3, 'bold')}{c.para(10, 40)}{c.button()}</div>"
        for _ in range(c.int(1, 4))
    )
    headline = f'<div data-overlay><h1 data-gt="text" style="color:#fff">{c.title(3, 7)}</h1></div>'
    if c.no_pictures:
        background = ""
    return (
        f'{background}<div style="position:relative">{c.bar()}<div class="col" style="padding:40px;'
        f'align-items:center">{headline}<div class="row" style="flex-wrap:wrap;justify-content:center;'
        f'align-items:flex-start">{cards}</div></div></div>'
    )


def _window(c: Ctx, z: int) -> str:
    w = c.int(int(c.width * 0.3), int(c.width * 0.65))
    h = c.int(int(c.height * 0.3), int(c.height * 0.7))
    x, y = c.int(-40, c.width - w + 40), c.int(30, c.height - h)
    kind = c.rng.choice(["photos", "text", "code", "chat"])
    if kind == "photos":
        size = c.int(90, 180)
        body = (
            '<div class="row" style="flex-wrap:wrap">'
            + "".join(
                c.pic(size, int(size * 0.75), radius=c.rng.choice([0, 6]))
                for _ in range(c.int(3, 12))
            )
            + "</div>"
        )
    elif kind == "code":
        body = f'<div class="mono">{_code(c, 40)}</div>'
    elif kind == "chat":
        body = "".join(
            f'<div class="row item">{c.avatar(32)}<div class="bubble">{c.para(4, 20)}</div></div>'
            for _ in range(10)
        )
    else:
        body = "".join(c.para(20, 60) for _ in range(6))
    return (
        f'<div class="window col" data-gt="chrome" data-layer="{z}" style="left:{x}px;top:{y}px;'
        f'width:{w}px;height:{h}px"><div class="bar row">{c.icons(3)}<b class="grow">{c.title(1, 3)}</b></div>'
        f'<div class="scroll" style="padding:10px">{body}</div></div>'
    )


def desktop(c: Ctx) -> str:
    hue = c.int(0, 359)
    wallpaper = (
        f'<div style="position:fixed;inset:0;background:linear-gradient({c.int(0, 180)}deg,'
        f'hsl({hue} 50% 35%),hsl({(hue + 70) % 360} 50% 60%))"></div>'
    )
    if not c.no_pictures and c.chance(0.7):
        wallpaper = c.pic(
            "100vw", "100vh", tags=("background",), style="position:fixed;left:0;top:0;"
        )
    icons = []
    for i in range(c.int(0, 9)):
        icon = '<i class="file" data-layer="2"></i>'
        if c.chance(0.4):
            icon = c.pic(64, 48, tags=("thumbnail",), hard=False, z=2)
            if c.no_pictures:
                icon = f'<div data-layer="2">{icon}</div>'
        icons.append(
            f'<div class="desk" style="right:{24 + (i // 6) * 110}px;top:{50 + (i % 6) * 100}px">'
            f"{icon}<div data-overlay>{c.line(1, 2)}</div></div>"
        )
    icons = "".join(icons)
    windows = "".join(_window(c, 10 * (i + 1)) for i in range(c.int(1, 3)))
    dock = (
        f'<div class="dock row" data-gt="chrome" data-layer="90">'
        f"{''.join(f'<i style="background:hsl({c.int(0, 359)} 60% 55%)"></i>' for _ in range(c.int(6, 14)))}</div>"
    )
    menu = f'<div class="menubar row" data-gt="chrome" data-layer="90">{"".join(c.button() for _ in range(5))}</div>'
    return f"{wallpaper}{icons}{windows}{menu}{dock}"


def flat(c: Ctx) -> str:
    """Nothing but boxes that have the outline of a picture."""
    c.no_pictures = True
    blocks = []
    for _ in range(c.int(0, 14)):
        hue = c.int(0, 359)
        fill = c.rng.choice(
            [
                "var(--card)",
                f"hsl({hue} 60% 50%)",
                f"linear-gradient(135deg,hsl({hue} 60% 45%),hsl({(hue + 90) % 360} 60% 60%))",
                "repeating-linear-gradient(45deg,var(--alt) 0 8px,var(--card) 8px 16px)",
            ]
        )
        text = c.line(1, 4, "bold") if c.chance(0.6) else ""
        blocks.append(
            f'<div data-gt="chrome" style="width:{c.int(80, 420)}px;height:{c.int(60, 260)}px;'
            f"background:{fill};border:1px solid var(--line);border-radius:{c.rng.choice([0, 8, 20])}px;"
            f'padding:12px;box-sizing:border-box">{text}</div>'
        )
    return (
        f'<div class="col full">{c.bar() if c.chance(0.6) else ""}<div class="row" '
        f'style="flex-wrap:wrap;padding:24px;gap:{c.int(0, 24)}px">{"".join(blocks)}</div></div>'
    )


LAYOUTS = {
    f.__name__: f
    for f in (
        chat,
        feed,
        gallery,
        article,
        editor,
        terminal,
        document,
        settings,
        desktop,
        video,
        landing,
        flat,
    )
}
PHONE_LAYOUTS = {"chat", "feed", "gallery", "article", "flat", "landing"}
SERIF_LAYOUTS = {"article", "document"}


def stylesheet(rng: random.Random, layout: str, theme: str) -> str:
    colours = "".join(f"--{k}:{v};" for k, v in THEMES[theme].items())
    family = rng.choice(SERIF if layout in SERIF_LAYOUTS and rng.random() < 0.7 else SANS)
    size = rng.choice([12, 13, 14, 15, 17])
    pad = rng.choice([4, 8, 12, 18])
    return f"""
:root{{{colours}--pad:{pad}px}}
html,body{{margin:0;width:100%;height:100%;overflow:hidden}}
body{{background:var(--bg);color:var(--fg);font:{size}px/1.45 {family}}}
p{{margin:var(--pad) 0}} pre{{white-space:pre-wrap}}
.mono{{font-family:{rng.choice(MONO)};white-space:pre}}
.row{{display:flex;align-items:center;gap:var(--pad)}}
.col{{display:flex;flex-direction:column;gap:var(--pad);min-width:0;min-height:0}}
.col>*{{flex-shrink:0}} .col>.scroll,.col>.col.grow{{flex-shrink:1}}
.full{{height:100%;gap:0}} .grow{{flex:1;min-width:0}}
.scroll{{flex:1;min-height:0;overflow:hidden}}
.end{{justify-content:flex-end;min-height:100%;padding:var(--pad)}}
.scroll>.end{{height:100%;overflow:hidden}}
.one{{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.bold{{font-weight:700}} .dim{{color:var(--dim)}}
.bar{{flex:none;position:relative;background:var(--card);padding:var(--pad) 14px;border-bottom:1px solid var(--line)}}
.bottom{{border-top:1px solid var(--line)}}
.side{{width:240px;flex:none;overflow:hidden;background:var(--card);border-right:1px solid var(--line);padding:var(--pad)}}
.item{{padding:calc(var(--pad)/2) 0}} .rule{{border-bottom:1px solid var(--line)}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px}}
.bubble{{background:var(--card);border-radius:14px;padding:0 12px;max-width:70%}}
.mine{{background:var(--alt)}}
.quote{{border-left:4px solid var(--accent);background:var(--alt);padding:2px 12px;border-radius:4px;max-width:70%}}
.cell{{border:1px solid var(--line);padding:4px}}
.pane{{overflow:hidden;padding:8px;border-right:1px solid var(--line);gap:0}}
.btn{{background:var(--alt);border-radius:6px;padding:2px 10px;white-space:nowrap}}
.icon{{width:16px;height:16px;flex:none;background:var(--dim)}}
.toggle{{width:36px;height:20px;border-radius:10px;background:var(--accent)}}
.caption{{position:absolute;left:0;right:0;bottom:0;padding:2px 8px;color:#fff;background:linear-gradient(transparent,#000b)}}
.subtitle{{position:absolute;left:15%;right:15%;bottom:48px;text-align:center;color:#fff;text-shadow:0 0 4px #000;font-size:1.3em}}
.controls{{position:absolute;left:0;right:0;bottom:0;padding:8px;background:#0009}}
.progress{{height:4px;background:#fff8}}
.window{{position:fixed;gap:0;background:var(--card);border-radius:12px;overflow:hidden;box-shadow:0 12px 40px #0008}}
.dock{{position:fixed;bottom:6px;left:50%;transform:translateX(-50%);padding:8px;background:var(--card);border-radius:16px}}
.dock i{{width:40px;height:40px;border-radius:10px;display:block}}
.menubar{{position:fixed;left:0;right:0;top:0;height:26px;background:var(--card)}}
.desk{{position:fixed;width:90px;display:flex;flex-direction:column;align-items:center;color:#fff;text-shadow:0 0 3px #000}}
.desk .one{{max-width:90px}}
.file{{display:block;width:40px;height:50px;background:#e5e7eb;border-radius:3px}}
.mask *{{box-shadow:none!important;text-shadow:none!important}}
.mask [data-overlay]{{visibility:hidden!important}}
.mask [data-gt=picture]{{background:#f0f!important;filter:none!important;opacity:1!important}}
.mask img[data-gt=picture]{{object-position:-100000px 0!important}}
"""
