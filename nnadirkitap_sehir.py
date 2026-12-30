#!/usr/bin/env python3
"""
Nadirkitap: kitap adına göre ara, sahafları şehre göre filtrele.

Kurulum:   pip install requests beautifulsoup4
Kullanım:  python nadirkitap_sehir.py "Kitap adı" --sehir Ankara İstanbul
           python nadirkitap_sehir.py "Kitap adı"            (şehir vermezsen şehir bazlı özet)
Seçenekler:
  --refresh        sahaf->şehir haritasını yeniden çıkar (varsayılan: önbellekten okur)
  --max-pages N    arama sonucunda en fazla N sayfa gez (varsayılan 5)
  --template URL   şehir filtresi URL'si bulunamazsa elle ver, örn:
                   "https://www.nadirkitap.com/sahaflar.php?sehir={value}"
                   ({value} = select değeri, {sehir} = şehir adı)
  --dump           HTML'leri debug_*.html olarak kaydet (parse tutmazsa bana gönder)
"""
import argparse, csv, json, re, sys, time, unicodedata
from pathlib import Path
from urllib.parse import quote, urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://www.nadirkitap.com/"
SAHAFLAR = BASE + "sahaflar.php?favori=0"
SEARCH = BASE + "kitapara_sonuc.php"
CACHE = Path("nadirkitap_sahaf_sehir.json")
DELAY = 1.0  # siteyi yormamak için istekler arası bekleme (sn)

SELLER_RE = re.compile(r"-sahaf(\d+)\.html")
PRICE_RE = re.compile(
    r"(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|\d+(?:,\d{1,2})?)\s*TL(?!\s*ve\s+[uü]zeri)",
    re.I,
)

ILLER = """Adana Adıyaman Afyonkarahisar Ağrı Aksaray Amasya Ankara Antalya Ardahan Artvin Aydın
Balıkesir Bartın Batman Bayburt Bilecik Bingöl Bitlis Bolu Burdur Bursa Çanakkale Çankırı Çorum
Denizli Diyarbakır Düzce Edirne Elazığ Erzincan Erzurum Eskişehir Gaziantep Giresun Gümüşhane
Hakkari Hatay Iğdır Isparta İstanbul İzmir Kahramanmaraş Karabük Karaman Kars Kastamonu Kayseri
Kilis Kırıkkale Kırklareli Kırşehir Kocaeli Konya Kütahya Malatya Manisa Mardin Mersin Muğla Muş
Nevşehir Niğde Ordu Osmaniye Rize Sakarya Samsun Şanlıurfa Siirt Sinop Şırnak Sivas Tekirdağ
Tokat Trabzon Tunceli Uşak Van Yalova Yozgat Zonguldak""".split()


def norm(s: str) -> str:
    """Türkçe karakterleri sadeleştir, küçük harfe çevir."""
    s = s.replace("İ", "i").replace("I", "ı").lower()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.replace("ı", "i")


def session():
    s = requests.Session()
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
        "Accept-Language": "tr-TR,tr;q=0.9",
    })
    return s


def fetch(s, url, dump=None, **kw):
    time.sleep(DELAY)
    r = s.request(kw.pop("method", "GET"), url, timeout=30, **kw)
    r.raise_for_status()
    if dump:
        Path(f"debug_{dump}.html").write_text(r.text, encoding="utf-8")
    return BeautifulSoup(r.text, "html.parser")


# ---------------------------------------------------------------- sahaf -> şehir
def sellers_from(soup):
    out = {}
    for a in soup.find_all("a", href=SELLER_RE):
        sid = SELLER_RE.search(a["href"]).group(1)
        name = a.get_text(" ", strip=True)
        if name:
            out[sid] = name
    return out


def find_city_select(soup):
    for sel in soup.find_all("select"):
        names = [o.get_text(strip=True) for o in sel.find_all("option")]
        if "Ankara" in names and "İzmir" in names:
            return sel
    return None


def build_map(s, only=None, template=None, dump=False):
    soup = fetch(s, SAHAFLAR, dump="sahaflar" if dump else None)
    base = sellers_from(soup)
    sel = find_city_select(soup)

    cities = {}  # şehir adı -> değer
    if sel is not None:
        for o in sel.find_all("option"):
            nm = o.get_text(strip=True)
            if nm in ILLER:
                cities[nm] = o.get("value") or nm
    else:
        cities = {c: c for c in ILLER}
    if only:
        cities = {c: v for c, v in cities.items() if norm(c) in only}
        if not cities:
            sys.exit("Geçerli bir şehir adı bulunamadı. Örnek: --sehir Ankara İstanbul")

    def request_for(city, value):
        if template:
            url = template.format(value=quote(str(value)), sehir=quote(city))
            return fetch(s, url, dump=f"sehir_{city}" if dump else None)
        if sel is None:
            sys.exit("Şehir seçici formu bulunamadı. Tarayıcıda F12 > Network ile "
                     "'SATICI BUL' isteğini bulup URL'yi --template ile verin.")
        form = sel.find_parent("form")
        action = urljoin(SAHAFLAR, (form.get("action") if form else None) or "sahaflar.php")
        method = ((form.get("method") if form else None) or "GET").upper()
        data = {i["name"]: i.get("value", "") for i in (form.find_all("input") if form else [])
                if i.get("name") and i.get("type") in ("hidden", None, "text")}
        data[sel.get("name")] = value
        key = "params" if method == "GET" else "data"
        return fetch(s, action, method=method, dump=f"sehir_{city}" if dump else None, **{key: data})

    seller_city, same = {}, 0
    for i, (city, value) in enumerate(cities.items(), 1):
        res = sellers_from(request_for(city, value))
        if base and len(res) >= 0.9 * len(base) and len(res) > 5:
            same += 1  # filtre uygulanmamış gibi görünüyor
        for sid, name in res.items():
            seller_city[sid] = {"name": name, "city": city}
        print(f"[{i}/{len(cities)}] {city}: {len(res)} sahaf", file=sys.stderr)
    if same > len(cities) // 2:
        sys.exit("Şehir filtresi uygulanmıyor gibi (her şehirde aynı liste geldi). "
                 "Büyük ihtimalle filtre JavaScript/AJAX ile çalışıyor: F12 > Network'te "
                 "isteği bulup --template ile verin.")
    return seller_city, list(cities)


# ---------------------------------------------------------------- kitap arama
def to_float(txt):
    return float(txt.replace(".", "").replace(",", "."))


def find_cards(soup):
    """Tek fiyat içeren en dış kapsayıcıları ürün kartı say."""
    cand = []
    for el in soup.find_all(["li", "div", "article", "tr"]):
        t = el.get_text(" ", strip=True)
        if len(t) > 700 or len(PRICE_RE.findall(t)) != 1:
            continue
        if el.find("a", href=True):
            cand.append(el)
    ids = {id(e) for e in cand}
    return [e for e in cand if id(e.parent) not in ids]


def parse_items(soup, name_index):
    items = []
    for card in find_cards(soup):
        price = to_float(PRICE_RE.search(card.get_text(" ", strip=True)).group(1))
        sid, sname = None, None
        a = card.find("a", href=SELLER_RE)
        if a:
            sid = SELLER_RE.search(a["href"]).group(1)
            sname = a.get_text(" ", strip=True) or None
        if not sid:  # satıcı linki yoksa metinden isimle eşleştir
            ntext = norm(card.get_text(" ", strip=True))
            for nn, (i, nm) in name_index:
                if nn and nn in ntext:
                    sid, sname = i, nm
                    break
        links = [x for x in card.find_all("a", href=True)
                 if not SELLER_RE.search(x["href"]) and x.get_text(strip=True)]
        if not links:
            continue
        title_a = max(links, key=lambda x: len(x.get_text(strip=True)))
        items.append({
            "title": title_a.get_text(" ", strip=True),
            "price": price,
            "seller_id": sid,
            "seller": sname,
            "url": urljoin(BASE, title_a["href"]),
        })
    return items


def next_page(soup, cur_url):
    a = soup.find("a", rel="next")
    if not a:
        for x in soup.find_all("a", href=True):
            if x.get_text(strip=True) in ("»", "›", ">", "Sonraki", "İleri", "Sonraki Sayfa"):
                a = x
                break
    return urljoin(cur_url, a["href"]) if a else None


def search(s, query, seller_map, max_pages, dump=False):
    name_index = sorted(((norm(v["name"]), (k, v["name"])) for k, v in seller_map.items()),
                        key=lambda x: -len(x[0]))
    url = f"{SEARCH}?kelime={quote(query)}"
    seen, out = set(), []
    for p in range(1, max_pages + 1):
        soup = fetch(s, url, dump=f"arama{p}" if dump else None)
        items = [i for i in parse_items(soup, name_index) if i["url"] not in seen]
        if not items:
            break
        for i in items:
            seen.add(i["url"])
        out += items
        print(f"  sayfa {p}: {len(items)} ilan", file=sys.stderr)
        url = next_page(soup, url)
        if not url:
            break
    return out


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kitap")
    ap.add_argument("--sehir", nargs="*", default=[])
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--max-pages", type=int, default=5)
    ap.add_argument("--template")
    ap.add_argument("--dump", action="store_true")
    a = ap.parse_args()

    s = session()
    wanted = {norm(c) for c in a.sehir}
    cache = {"cities_done": [], "sellers": {}}
    if CACHE.exists() and not a.refresh:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
        if "cities_done" not in cache:  # eski biçim: tüm şehirler yapılmış
            cache = {"cities_done": ILLER[:], "sellers": cache}
    need = [c for c in ILLER if (not wanted or norm(c) in wanted)
            and c not in cache["cities_done"]]
    if need:
        print(f"Sahaf haritası çıkarılıyor: {', '.join(need) if wanted else 'tüm şehirler'}",
              file=sys.stderr)
        new, done = build_map(s, {norm(c) for c in need}, a.template, a.dump)
        cache["sellers"].update(new)
        cache["cities_done"] = sorted(set(cache["cities_done"]) | set(done))
        CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    else:
        print("Sahaf haritası önbellekten yüklendi.", file=sys.stderr)
    seller_map = cache["sellers"]

    items = search(s, a.kitap, seller_map, a.max_pages, a.dump)
    for i in items:
        info = seller_map.get(i["seller_id"] or "", {})
        i["city"] = info.get("city", "?")
        i["seller"] = i["seller"] or info.get("name", "?")

    if not items:
        sys.exit("Hiç ilan parse edilemedi. --dump ile çalıştırıp debug_arama1.html'i kontrol edin.")

    if wanted:
        items = [i for i in items if norm(i["city"]) in wanted]
    items.sort(key=lambda i: i["price"])

    if not wanted:  # şehir bazlı özet
        from collections import Counter
        print("\nŞehir bazlı ilan sayısı:")
        for c, n in Counter(i["city"] for i in items).most_common():
            print(f"  {c}: {n}")
    print(f"\n{len(items)} ilan:\n")
    for i in items:
        print(f"{i['price']:>9.2f} TL | {i['city']:<12} | {i['seller'][:28]:<28} | {i['title'][:60]}")
        print(f"{'':>11}{i['url']}")

    out = Path("nadirkitap_sonuc.csv")
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["price", "city", "seller", "title", "url"],
                           extrasaction="ignore")
        w.writeheader()
        w.writerows(items)
    print(f"\nCSV: {out.resolve()}")


if __name__ == "__main__":
    main()
