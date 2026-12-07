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
# site feed: products in the 6 categories without images
raw = requests.get(g.FEED_URL, timeout=120).text
ours = {r["id"] for r in rows}
noimg = []; notin = 0; total = 0
for blk in raw.split("<item>")[1:]:
    pid = g.tag(blk, "g:id"); img = g.tag(blk, "g:image_link") or ""
    types = re.findall(r"<g:product_type>(.*?)</g:product_type>", blk, re.S)
    if not any(t.strip().startswith(p) for t in types for p, _ in g.CATEGORIES): continue
    total += 1
    if pid not in ours:
        notin += 1
        if not img.strip(): noimg.append(pid)
print("CAT6_TOTAL", total, "NOT_IN_SET", notin, "OF_WHICH_NO_IMAGE", len(noimg))
