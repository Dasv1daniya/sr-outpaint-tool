"""Visual primitives for the desktop workspace. Sizes follow the Tk display scale."""
import random
from tkinter import ttk
from PIL import Image, ImageDraw, ImageFilter, ImageTk

FONT = "Microsoft YaHei UI"
PAPER = "#FFFFFF"
DESK = "#EFF4F5"
INK = "#163239"
MUTED = "#536D73"
FAINT = "#829599"
SEA = "#006D65"
MINT = "#E0F4EE"
WELL = "#F5F9F9"
LINE = "#D8E4E4"
FOCUS = "#008379"
DANGER = "#A83240"


_scale = 1.0


def px(n):
    return round(n * _scale)


def _tile(fill, radius, outline=None, shadow=False, under=PAPER):
    """Nine-slice tile, so resizing a panel doesn't repaint the entire window."""
    pad = 4 if shadow else 0
    side = (radius + pad) * 2 + (80 if shadow else 16)
    k = 4
    im = Image.new("RGBA", (side*k, side*k))
    a, b = pad*k, (side-pad)*k - 1
    if shadow:
        ImageDraw.Draw(im).rounded_rectangle((a, a+k, b, b+k), radius*k, (0, 0, 0, 24))
        im = im.filter(ImageFilter.GaussianBlur(2*k))
    ImageDraw.Draw(im).rounded_rectangle((a, a, b, b), radius*k, fill, outline, k)
    base = Image.new("RGB", im.size, under)
    base.paste(im, mask=im.getchannel("A"))
    return ImageTk.PhotoImage(base.resize((side, side), Image.Resampling.LANCZOS))


def configure_theme(root):
    global _scale
    _scale = min(2, max(.8, float(root.tk.call("tk", "scaling")) * .75))
    st = ttk.Style(root)
    st.theme_use("clam")
    root.configure(bg=DESK)
    root.ui_images = []

    def surface(style, radius, normal, states=(), *, label=None, shadow=False):
        # Keep native ttk focus, keyboard navigation and button state handling.
        def tile(colors):
            under = DESK if shadow or style == "Log.TButton" else PAPER
            if style == "Mode.TRadiobutton":
                under = WELL
            image = _tile(colors[0], radius, outline=colors[1], shadow=shadow, under=under)
            root.ui_images.append(image)
            return image

        name = style + ".surface"
        st.element_create(name, "image", tile(normal),
                          *((*state.split(), tile(colors)) for state, colors in states),
                          border=radius + (4 if shadow else 0), padding=0, width=1, height=1, sticky="nsew")
        layout = {"sticky": "nsew"}
        if label:
            layout["children"] = [(label + ".padding", {"sticky": "nsew", "children": [
                (label + ".label", {"sticky": "nsew"})]})]
        else:
            layout["children"] = [("Frame.padding", {"sticky": "nsew"})]
        st.layout(style, [(name, layout)])

    st.configure(".", background=PAPER, foreground=INK, font=(FONT, 10), borderwidth=0)
    st.configure("Desk.TFrame", background=DESK)
    st.configure("TLabel", background=PAPER)
    st.configure("Title.TLabel", font=(FONT, 14, "bold"))
    st.configure("Head.TLabel", font=(FONT, 12, "bold"))
    st.configure("Soft.TLabel", foreground=MUTED, font=(FONT, 9))
    st.configure("Desk.TLabel", background=DESK, foreground=MUTED, font=(FONT, 9))
    st.configure("Good.TLabel", foreground=SEA, font=(FONT, 9, "bold"))
    surface("Panel.TFrame", px(14), (PAPER, None), shadow=True)
    surface("Inset.TFrame", px(11), (WELL, None))
    for style, base, hover, pressed, fg in (
        ("TButton", WELL, "#EAF1F1", LINE, INK),
        ("Tint.TButton", MINT, "#C9ECE4", "#B6E1D8", SEA),
        ("Action.TButton", SEA, "#007D73", "#00574E", PAPER),
        ("Ghost.TButton", "#FFF1EF", "#FFE3E0", "#FDD9D9", DANGER),
        ("Link.TButton", PAPER, WELL, MINT, SEA),
        ("Log.TButton", DESK, "#E3ECEC", LINE, MUTED),
    ):
        surface(style, px(8), (base, None), [
            ("disabled", (WELL, None)), ("pressed", (pressed, None)),
            ("focus", (hover, INK)), ("active", (hover, None)),
        ], label="Button")
        action = style == "Action.TButton"
        st.configure(style, foreground=fg, anchor="center", width=0,
                     font=(FONT, 11, "bold") if action else (FONT, 10),
                     padding=(px(12), px(10 if action else 7)))
        st.map(style, foreground=[("disabled", FAINT)])
    for style, base, selected, fg, highlight in (
        ("Mode.TRadiobutton", WELL, PAPER, INK, "#C6DAD8"),
        ("Scale.TRadiobutton", WELL, MINT, SEA, SEA),
    ):
        surface(style, px(7), (base, None), [
            ("disabled", (WELL, LINE)), ("pressed", ("#BDE7DF", SEA)),
            ("focus selected", (selected, INK)), ("selected", (selected, highlight)),
            ("focus", (base, FOCUS)), ("active", ("#E6F1F0", LINE)),
        ], label="Radiobutton")
        st.configure(style, font=(FONT, 10, "bold"), foreground=MUTED, anchor="center",
                     padding=(px(10), px(7)), width=0)
        st.map(style, foreground=[("disabled", FAINT), ("selected", fg), ("active", SEA)])
    for style in ("TEntry", "TCombobox"):
        st.configure(style, fieldbackground=WELL, background=WELL, lightcolor=WELL,
                     darkcolor=WELL, bordercolor="#A9BDBF", arrowcolor=INK, padding=px(8),
                     selectbackground=MINT, selectforeground=INK)
        st.map(style, fieldbackground=[("disabled", DESK), ("readonly", WELL)],
               bordercolor=[("focus", FOCUS), ("active", SEA)])
    for part, color in (("trough", LINE), ("pbar", SEA)):
        tile = _tile(color, px(3), under=DESK if part == "trough" else LINE)
        root.ui_images.append(tile)
        st.element_create("Lake." + part, "image", tile, border=px(3),
                          width=px(6), height=px(6), padding=0)
    st.layout("Horizontal.TProgressbar", [
        ("Lake.trough", {"sticky": "nsew", "children": [
            ("Lake.pbar", {"side": "left", "sticky": "ns"})]})])
    st.configure("Vertical.TScrollbar", background=LINE, troughcolor=WELL,
                 bordercolor=WELL, lightcolor=LINE, darkcolor=LINE,
                 arrowcolor=MUTED, arrowsize=px(10))


def landscape(size, *, logo=False):
    """Draw the same mountain and lake motif in the toolbar and the empty queue."""
    w, h = size
    if logo:
        scale = 4
        im = Image.new("RGBA", (w*scale, h*scale))
        draw = ImageDraw.Draw(im)
        draw.rounded_rectangle((0, 0, w*scale-1, h*scale-1), w, fill=SEA)
        draw.ellipse((w*2.34, h*.68, w*3.12, h*1.46), fill="#FFE7A4")
        draw.polygon([(w*.4, h*3), (w*1.6, h*1.12), (w*2.8, h*3)], fill=PAPER)
        draw.polygon([(w*1.7, h*3), (w*2.74, h*1.86), (w*3.6, h*3)], fill="#71DCC5")
    else:
        # Draw at a fixed design resolution, then resample for the current DPI.
        im = _prints()
    return ImageTk.PhotoImage(im.resize((w, h), Image.Resampling.LANCZOS))


def _prints():
    rng = random.Random(12)
    stack = Image.new("RGBA", (800, 520))
    for angle, x, y, paper in [(12, 87, 69, "#A6DBCF"), (-6, 156, 64, PAPER)]:
        frame = Image.new("RGBA", (548, 384))
        ImageDraw.Draw(frame).rounded_rectangle((0, 0, 547, 383), 40, fill=paper)
        if paper == PAPER:
            photo = Image.new("RGB", (500, 336))
            d = ImageDraw.Draw(photo)
            for i in range(336):
                mix = min(i / 200, 1)
                d.line((0, i, 500, i), fill=(int(93+148*mix), int(188+48*mix), 210))
            d.ellipse((305, 48, 401, 144), fill="#FFE3A0")
            d.polygon([(0, 165), (78, 91), (115, 127), (218, 36), (357, 184),
                       (445, 107), (500, 135), (500, 260), (0, 260)], fill="#64B6B2")
            d.polygon([(145, 101), (218, 36), (285, 108), (233, 83),
                       (216, 95), (195, 76)], fill="#F7FAE9")
            d.polygon([(0, 98), (93, 140), (268, 212), (500, 122),
                       (500, 240), (0, 240)], fill="#208788")
            d.rectangle((0, 219, 500, 336), fill="#80D5C8")
            for _ in range(48):
                x0, y0 = rng.randrange(500), rng.randrange(222, 336)
                d.line((x0, y0, x0+rng.randrange(8, 76), y0), fill="#B4EBDB", width=3)
            for edge, direction, base in [(500, -1, 230), (0, 1, 266)]:
                d.polygon([(edge, base-72), (edge+direction*256, base),
                           (edge, 353)], fill="#105861")
                for i in range(0, 216, 14):
                    cx = edge + direction*i
                    cy = base - (216-i)//4
                    ht = rng.randint(40, 88)*(230-i)//160
                    d.polygon([(cx-14, cy+8), (cx, cy-ht), (cx+14, cy+8)], fill="#105861")
            mask = Image.new("L", photo.size)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, 499, 335), 24, fill=255)
            frame.paste(photo, (24, 24), mask)
        frame = frame.rotate(angle, expand=True, resample=Image.Resampling.BICUBIC)
        offset = (x-(frame.width-548)//2, y-(frame.height-384)//2)
        shade = Image.new("RGBA", stack.size)
        shade.paste((0, 0, 0, 36), (offset[0], offset[1]+12), frame.getchannel("A"))
        stack.alpha_composite(shade.filter(ImageFilter.GaussianBlur(13)))
        stack.alpha_composite(frame, offset)
    d = ImageDraw.Draw(stack)
    for x, y, r, c in [(708, 66, 44, SEA), (758, 126, 19, "#DE963E"), (50, 382, 27, SEA)]:
        s = r//4
        d.polygon([(x, y-r), (x+s, y-s), (x+r, y), (x+s, y+s), (x, y+r),
                   (x-s, y+s), (x-r, y), (x-s, y-s)], fill=c)
    return stack
