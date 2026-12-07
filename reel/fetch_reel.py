"""Downloads photos, names and prices of chosen products for a promo reel (manual run)."""
import json, os, re, sys, requests
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import generate as g

IDS = sys.argv[1].split(",")
OUT = "reel/assets"
os.makedirs(OUT, exist_ok=True)
xml = g.get(g.FEED_URL).decode("utf-8", "replace")
items = {}
for block in xml.split("<item>")[1:]:
    pid = g.tag(block, "g:id")
    if pid in IDS:
        items[pid] = {"name": g.tag(block, "title"), "price": re.sub(r"[^\d.]", "", g.tag(block, "g:price")),
                      "main": g.original(g.tag(block, "g:image_link")), "link": g.tag(block, "link")}
meta = []
for pid in IDS:
    p = items.get(pid)
    if not p:
        print("missing", pid); continue
    files = []
    m = re.match(r"(.*_)0(\.\w+)$", p["main"])
    urls = [p["main"]] + ([f"{m.group(1)}{n}{m.group(2)}" for n in range(1, 6)] if m else [])
    for k, u in enumerate(urls):
        data = g.get(u)
        if not data:
            if k: break
            continue
        fn = f"{pid}_{k}.jpg"
        open(os.path.join(OUT, fn), "wb").write(data)
        files.append(fn)
    meta.append({"id": pid, "name": g.clean_name(p["name"]), "price": g.fmt_price(p["price"]), "files": files})
for f in ["logo_plain.svg", "Logo.svg"]:
    d = g.get(g.SITE + "/image/assets/" + f)
    if d: open(os.path.join(OUT, f), "wb").write(d)
json.dump(meta, open(os.path.join(OUT, "meta.json"), "w"), ensure_ascii=False, indent=1)
print(json.dumps(meta, ensure_ascii=False))
