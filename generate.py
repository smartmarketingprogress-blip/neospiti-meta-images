"""Builds Meta catalog ad images for neospiti.eu.

Reads the public Google feed (OpenCart), keeps only the chosen furniture categories,
renders one 1:1 image per product (cut-out photo + room photo, name, price) and writes:
  site/img/<id>.jpg   the images
  site/feed.csv       supplementary feed for Meta Commerce Manager (id,image_link)
Unchanged products are skipped, so nightly runs only redo what changed.
"""
import csv, hashlib, html, io, json, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor

import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

SITE = "https://www.neospiti.eu"
FEED_URL = SITE + "/index.php?route=extension%2Ffeed%2Fgoogle_base"
LOGO_URL = SITE + "/image/assets/logo_plain.svg"
BASE_URL = os.environ.get("BASE_URL", "https://smartmarketingprogress-blip.github.io/neospiti-meta-images")
OUT = "site"
IMG_DIR = os.path.join(OUT, "img")
STATE = os.path.join(OUT, "state.json")
TEMPLATE_VERSION = "v2"  # bump to force a full re-render after design changes

# Feed product_type prefix -> label shown on the image
CATEGORIES = [
    ("Έπιπλα > Έπιπλα υποδοχής > Παπουτσοθήκες", "ΠΑΠΟΥΤΣΟΘΗΚΕΣ"),
    ("Έπιπλα > Έπιπλα τηλεόρασης", "ΣΥΝΘΕΤΑ ΤΗΛΕΟΡΑΣΗΣ"),
    ("Έπιπλα > Ντουλάπες", "ΝΤΟΥΛΑΠΕΣ"),
    ("Έπιπλα > Κρεβάτια", "ΚΡΕΒΑΤΙΑ"),
    ("Έπιπλα > Καναπέδες", "ΚΑΝΑΠΕΔΕΣ"),
    ("Στρώματα - Προϊόντα Ύπνου > Στρώματα", "ΣΤΡΩΜΑΤΑ"),
]

# Spare parts and accessories are not worth advertising on their own
EXCLUDE = re.compile(r"ΑΝΤΑΛΛΑΚΤΙΚ|ΑΔΙΑΒΡΟΧ|ΠΡΟΣΤΑΤΕΥΤΙΚ", re.I)
MIN_PRICE = 20

S = 1080
TEAL = (69, 166, 181)      # #45a6b5 from neospiti.eu
YELLOW = (255, 204, 50)    # #ffcc32
INK = (24, 24, 24)
GREY = (90, 90, 90)
QUALITY = int(os.environ.get("JPEG_QUALITY", "78"))
MAX_EXTRA = 5              # gallery photos are <code>_1.jpg ... _5.jpg

FONT_DIRS = ["/usr/share/fonts/truetype/dejavu/"]
def font(bold, size):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    for d in FONT_DIRS:
        p = os.path.join(d, name)
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    raise SystemExit("DejaVu fonts missing")

F_PRICE = font(True, 96)
F_NAME = font(True, 30)
F_CHIP = font(True, 24)

session = requests.Session()
session.headers["User-Agent"] = "Mozilla/5.0 (NeoSpitiMetaImages)"

def get(url, tries=3):
    for i in range(tries):
        try:
            r = session.get(url, timeout=30)
            if r.status_code == 200:
                return r.content
            if r.status_code == 404:
                return None
        except requests.RequestException:
            pass
        time.sleep(1 + i)
    return None

def tag(block, name):
    m = re.search(r"<%s>(?:<!\[CDATA\[)?([\s\S]*?)(?:\]\]>)?</%s>" % (name, name), block)
    return html.unescape(m.group(1).strip()) if m else ""

def original(url):
    """Cached 560px thumbnail -> 800px original in /image/catalog/."""
    url = url.replace("/image/cache/catalog/", "/image/catalog/")
    return re.sub(r"-\d+x\d+(\.\w+)$", r"\1", url)

def parse_feed(xml):
    out = []
    for block in xml.split("<item>")[1:]:
        pid = tag(block, "g:id")
        img = tag(block, "g:image_link")
        if not pid or not img:
            continue
        types = [html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", t)).strip()
                 for t in re.findall(r"<g:product_type>([\s\S]*?)</g:product_type>", block)]
        label = next((lab for pre, lab in CATEGORIES if any(t.startswith(pre) for t in types)), None)
        if not label:
            continue
        price = re.sub(r"[^\d.]", "", tag(block, "g:price"))
        name = tag(block, "title")
        if not price or float(price) < MIN_PRICE or EXCLUDE.search(name):
            continue
        out.append({
            "id": pid,
            "name": name,
            "price": price,
            "label": label,
            "category": next(t for t in types if any(t.startswith(p) for p, _ in CATEGORIES)),
            "main": original(img),
            "thumb": img,
        })
    return out

def gallery(p):
    """Main photo plus the numbered extra photos that exist on the site."""
    urls = [p["main"]]
    m = re.match(r"(.*_)0(\.\w+)$", p["main"])
    if m:
        for n in range(1, MAX_EXTRA + 1):
            u = f"{m.group(1)}{n}{m.group(2)}"
            data = get(u)
            if not data:
                break
            urls.append((u, data))
    return urls

def to_img(data):
    try:
        im = Image.open(io.BytesIO(data))
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            return bg
        return im.convert("RGB")
    except Exception:
        return None

def white_ratio(im):
    small = im.resize((60, 60))
    px = small.getdata()
    return sum(1 for r, g, b in px if r > 235 and g > 235 and b > 235) / 3600

def trim_white(im):
    """Crop away the white margin around a cut-out so the product fills its box."""
    g = im.convert("L").point(lambda v: 255 if v < 240 else 0)
    box = g.getbbox()
    if not box:
        return im
    pad = 12
    l, t, r, b = box
    return im.crop((max(0, l - pad), max(0, t - pad), min(im.width, r + pad), min(im.height, b + pad)))

def fit(canvas, im, box, cover, radius=0):
    x, y, w, h = box
    s = max(w / im.width, h / im.height) if cover else min(w / im.width, h / im.height)
    nw, nh = max(1, round(im.width * s)), max(1, round(im.height * s))
    r = im.resize((nw, nh), Image.LANCZOS)
    if cover:
        left, top = (nw - w) // 2, (nh - h) // 2
        r = r.crop((left, top, left + w, top + h))
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w, h), radius, fill=255)
        canvas.paste(r, (x, y), mask)
    else:
        canvas.paste(r, (x + (w - nw) // 2, y + (h - nh) // 2))

def fmt_price(p):
    v = float(p)
    if abs(v - round(v)) < 0.005:
        return f"{int(round(v)):,}€".replace(",", ".")
    return f"{v:,.2f}".replace(",", "#").replace(".", ",").replace("#", ".") + "€"

CODE = re.compile(r"\b(HM\d+(\.\d+)?[A-Z]?|\d{3}-\d{2,3}-\d{3}|\d{7,}[A-Z0-9]*|[A-Z0-9]*\d{6,}[A-Z0-9]*)\b", re.I)
def clean_name(n):
    n = CODE.sub("", n)
    n = re.sub(r"[“”\"]", "", n)
    return re.sub(r"\s{2,}", " ", n).strip(" -,")

def wrap(draw, text, fnt, maxw, lines=2):
    words, out, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=fnt) <= maxw:
            cur = t
        else:
            out.append(cur)
            cur = w
            if len(out) == lines:
                break
    if len(out) < lines and cur:
        out.append(cur)
    out = out[:lines]
    if len(out) == lines and " ".join(out) != text:
        last = out[-1]
        while last and draw.textlength(last + "…", font=fnt) > maxw:
            last = last[:-1]
        out[-1] = last.rstrip() + "…"
    return out

LOGO = None

def render(p):
    main = get(p["main"]) or get(p["thumb"])
    imgs = []
    if main:
        im = to_img(main)
        if im is not None:
            imgs.append(im)
    for item in gallery(p)[1:]:
        im = to_img(item[1])
        if im is not None:
            imgs.append(im)
    if not imgs:
        return None
    # The site's first photo (_0) is the hero shot; extra photos can be dimension drawings,
    # so they are only used as the room photo (clearly not a white-background shot).
    cut, extras = imgs[0], imgs[1:]
    hero_is_room = white_ratio(cut) < 0.3
    life = None
    if not hero_is_room:
        life_c = [(white_ratio(i), i) for i in extras if i.width >= i.height * 0.75]
        life_c = [t for t in life_c if t[0] < 0.3]
        life = min(life_c, key=lambda t: t[0])[1] if life_c else None

    c = Image.new("RGB", (S, S), TEAL)
    card = Image.new("RGB", (1000, 1000), (255, 255, 255))
    d = ImageDraw.Draw(card)

    # category chip, top-left
    cw = d.textlength(p["label"], font=F_CHIP) + 40
    d.rounded_rectangle((40, 44, 40 + cw, 94), 25, fill=YELLOW)
    d.text((60, 56), p["label"], font=F_CHIP, fill=INK)

    if LOGO is not None:
        lh = 104
        lw = round(LOGO.width * lh / LOGO.height)
        lg = LOGO.resize((lw, lh), Image.LANCZOS)
        card.paste(lg, (1000 - lw - 36, 18), lg)

    top, h = 145, 555
    if life is not None:
        fit(card, trim_white(cut), (30, top, 420, h), False)
        fit(card, life, (470, top, 500, h), True, 20)
    elif hero_is_room:
        fit(card, cut, (40, top, 920, h), True, 20)
    else:
        fit(card, trim_white(cut), (50, top, 900, h), False)

    y = 725
    for line in wrap(d, clean_name(p["name"]), F_NAME, 900):
        d.text((50, y), line, font=F_NAME, fill=GREY)
        y += 40
    price = fmt_price(p["price"])
    py = 825
    d.text((46, py), price, font=F_PRICE, fill=INK)
    l, t, r, b = d.textbbox((46, py), price, font=F_PRICE)
    d.rectangle((50, b + 14, 50 + min(r - 46, 260), b + 22), fill=YELLOW)

    mask = Image.new("L", (1000, 1000), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 1000, 1000), 36, fill=255)
    c.paste(card, (40, 40), mask)
    return c

def key_of(p):
    raw = "|".join([TEMPLATE_VERSION, p["name"], p["price"], p["label"], p["main"]])
    return hashlib.sha1(raw.encode()).hexdigest()[:10]

def load_logo():
    data = get(LOGO_URL)
    if not data:
        return None
    try:
        import cairosvg
        png = cairosvg.svg2png(bytestring=data, output_height=300)
        return Image.open(io.BytesIO(png)).convert("RGBA")
    except Exception as e:
        print("logo failed:", e)
        return None

def main():
    global LOGO
    os.makedirs(IMG_DIR, exist_ok=True)
    xml = get(FEED_URL)
    if not xml:
        sys.exit("Could not download feed")
    products = parse_feed(xml.decode("utf-8", "replace"))
    print(f"products in chosen categories: {len(products)}")
    LOGO = load_logo()

    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
    limit = int(os.environ.get("LIMIT", "0"))
    todo = [p for p in products
            if state.get(p["id"]) != key_of(p) or not os.path.exists(os.path.join(IMG_DIR, p["id"] + ".jpg"))]
    if limit:
        todo = todo[:limit]
    print(f"to render: {len(todo)}")

    def work(p):
        try:
            im = render(p)
        except Exception as e:
            print("fail", p["id"], e)
            return p["id"], None
        if im is None:
            return p["id"], None
        im.save(os.path.join(IMG_DIR, p["id"] + ".jpg"), "JPEG", quality=QUALITY, optimize=True, progressive=True)
        return p["id"], key_of(p)

    done = 0
    with ThreadPoolExecutor(int(os.environ.get("WORKERS", "8"))) as ex:
        for pid, k in ex.map(work, todo):
            done += 1
            if k:
                state[pid] = k
            if done % 200 == 0:
                print(f"  {done}/{len(todo)}")
                json.dump(state, open(STATE, "w"))

    live = {p["id"] for p in products}
    for f in os.listdir(IMG_DIR):
        if f.endswith(".jpg") and f[:-4] not in live:
            os.remove(os.path.join(IMG_DIR, f))
            state.pop(f[:-4], None)
    json.dump(state, open(STATE, "w"))

    ready = [p for p in products if p["id"] in state and os.path.exists(os.path.join(IMG_DIR, p["id"] + ".jpg"))]
    with open(os.path.join(OUT, "feed.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "image_link", "custom_label_4"])
        for p in ready:
            w.writerow([p["id"], f"{BASE_URL}/img/{p['id']}.jpg?v={state[p['id']]}", "sm_ad_image"])
    catalog = [{"id": p["id"], "n": clean_name(p["name"]), "c": p["label"], "p": fmt_price(p["price"]),
                "v": state[p["id"]]} for p in ready]
    with open(os.path.join(OUT, "products.json"), "w", encoding="utf-8") as fh:
        json.dump({"updated": time.strftime("%d/%m/%Y"), "items": catalog}, fh, ensure_ascii=False, separators=(",", ":"))
    with open("gallery.html", encoding="utf-8") as src, open(os.path.join(OUT, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(src.read())
    total = sum(os.path.getsize(os.path.join(IMG_DIR, f)) for f in os.listdir(IMG_DIR))
    print(f"feed rows: {len(ready)}, images size: {total/1e6:.0f} MB")

if __name__ == "__main__":
    main()
