"""Build PhotoShelf's original geometric app assets."""

from PIL import Image, ImageDraw


def photo(size, colors):
    w, h = size
    obj = Image.new("RGBA", size)
    d = ImageDraw.Draw(obj)
    r = int(w * 0.07)
    d.rounded_rectangle((0, 0, w - 1, h - 1), r, "white", "#dee6e9", width=2)
    d.rounded_rectangle((0.07 * w, 0.065 * h, 0.93 * w, 0.82 * h), r * 0.72, colors[0])
    d.ellipse((0.37 * w, 0.2 * h, 0.63 * w, 0.2 * h + 0.26 * w), colors[1])
    d.pieslice((0.19 * w, 0.46 * h, 0.81 * w, 1.06 * h), 180, 360, colors[1])
    d.rounded_rectangle((0.1 * w, 0.89 * h, 0.56 * w, 0.92 * h), 5, colors[1])
    return obj


im = Image.new("RGBA", (1024, 1024))
d = ImageDraw.Draw(im)
d.rounded_rectangle((35, 35, 989, 989), 212, "#117463")
for x, y, c in [(210, 196, "#9ee3c1"), (284, 276, "white")]:
    d.rounded_rectangle((x, y, x + 508, y + 550), 58, c, outline="#117463", width=15)
d.rounded_rectangle((354, 350, 724, 705), 28, "#15333c")
d.ellipse((555, 402, 652, 499), "#fecb71")
d.polygon(
    [
        (354, 604),
        (455, 505),
        (590, 635),
        (656, 570),
        (724, 640),
        (724, 674),
        (354, 674),
    ],
    fill="#82d3b6",
)
d.rounded_rectangle((354, 660, 724, 705), 17, "#82d3b6")
im.save("assets/icon.png")
im.save("assets/icon.icns")
im.save(
    "assets/icon.ico",
    sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
)

bg = Image.new("RGBA", (840, 450))
b = ImageDraw.Draw(bg)
b.ellipse((100, 35, 740, 432), "#edf5f1")
for x, y, angle, colors in [
    (250, 254, 13, ("#ffe3b1", "#d7835e")),
    (590, 254, -13, ("#d0e0ee", "#476d89")),
    (420, 206, 0, ("#bfe5d3", "#197565")),
]:
    card = photo((252, 325), colors).rotate(
        angle, Image.Resampling.BICUBIC, expand=True
    )
    bg.alpha_composite(card, (x - card.width // 2, y - card.height // 2))
for x, y, s in [(106, 112, 20), (736, 90, 31), (770, 175, 14)]:
    b.polygon(
        [
            (x - s, y),
            (x - 5, y - 6),
            (x, y - s),
            (x + 5, y - 6),
            (x + s, y),
            (x + 5, y + 6),
            (x, y + s),
            (x - 5, y + 6),
        ],
        fill="#ecae53",
    )
bg.save("assets/welcome.png")
