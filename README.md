# neospiti-meta-images

Nightly GitHub Action that turns the neospiti.eu Google feed into designed 1:1 ad images for the Meta catalog
(cut-out photo + room photo, name, price). Only these categories: παπουτσοθήκες, σύνθετα τηλεόρασης,
ντουλάπες, κρεβάτια, καναπέδες, στρώματα (`CATEGORIES` in `generate.py`).

- Images: `https://smartmarketingprogress-blip.github.io/neospiti-meta-images/img/<product id>.jpg`
- Supplementary feed for Commerce Manager: `https://smartmarketingprogress-blip.github.io/neospiti-meta-images/feed.csv` (`id,image_link`)
- Gallery to share with the client: `https://smartmarketingprogress-blip.github.io/neospiti-meta-images/`
- Design changes: edit `render()` in `generate.py` and bump `TEMPLATE_VERSION` to re-render everything.
- Manual run: Actions → Build Meta images → Run workflow (set `limit` to test on a few products).
