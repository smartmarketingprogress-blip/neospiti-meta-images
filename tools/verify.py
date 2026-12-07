import csv, io, re, sys, requests
from concurrent.futures import ThreadPoolExecutor
from PIL import Image
sys.path.insert(0, ".")
import generate as g
BASE = g.BASE_URL
feed = requests.get(BASE + "/feed.csv", timeout=60).text
rows = list(csv.DictReader(io.StringIO(feed)))
def chk(r):
    try:
        x = requests.get(r["image_link"], timeout=60)
        if x.status_code != 200: return (r["id"], "http %d" % x.status_code)
        im = Image.open(io.BytesIO(x.content)); im.load()
        if im.size[0] < 500: return (r["id"], "small %s" % (im.size,))
        ex = im.convert("L").getextrema()
        if ex[1] - ex[0] < 30: return (r["id"], "blank")
    except Exception as e:
        return (r["id"], str(e)[:80])
with ThreadPoolExecutor(16) as ex:
    bad = [b for b in ex.map(chk, rows) if b]
print("SET_IMAGES", len(rows), "BAD", len(bad))
for b in bad[:50]: print("BAD", *b)
# site feed: products in the 6 categories that are not in the set
raw = g.session.get(g.FEED_URL, timeout=120).text
ours = {r["id"] for r in rows}
total = noimg = filt = 0; miss = []
for blk in raw.split("<item>")[1:]:
    pid = g.tag(blk, "g:id"); img = g.tag(blk, "g:image_link")
    types = [g.html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", t)).strip() for t in re.findall(r"<g:product_type>([\s\S]*?)</g:product_type>", blk)]
    if not any(t.startswith(p) for t in types for p, _ in g.CATEGORIES): continue
    total += 1
    if pid in ours: continue
    if not img: noimg += 1; continue
    price = re.sub(r"[^\d.]", "", g.tag(blk, "g:price")); name = g.tag(blk, "title")
    if not price or float(price) < g.MIN_PRICE or g.EXCLUDE.search(name): filt += 1; continue
    miss.append((pid, name[:60]))
print("CAT6_TOTAL", total, "IN_SET", len(ours), "NO_IMAGE_ON_SITE", noimg, "FILTERED_PARTS_CHEAP", filt, "OTHER_MISSING", len(miss))
for m in miss[:30]: print("MISS", *m)
