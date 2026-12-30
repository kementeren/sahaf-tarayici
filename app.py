import io
import json

import pandas as pd
import streamlit as st

import nnadirkitap_sehir as nk


def sahaf_haritasi(s, sehirler):
    """Sahaf -> şehir haritasını önbellekten al, eksik şehirleri tara."""
    cache = {"cities_done": [], "sellers": {}}
    if nk.CACHE.exists():
        cache = json.loads(nk.CACHE.read_text(encoding="utf-8"))
    hedef = sehirler or nk.ILLER
    eksik = [c for c in hedef if c not in cache["cities_done"]]
    if eksik:
        yeni, tamam = nk.build_map(s, {nk.norm(c) for c in eksik})
        cache["sellers"].update(yeni)
        cache["cities_done"] = sorted(set(cache["cities_done"]) | set(tamam))
        nk.CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return cache["sellers"]


def ara(kitap, sehirler, sayfa):
    s = nk.session()
    harita = sahaf_haritasi(s, sehirler)
    ilanlar = nk.search(s, kitap, harita, sayfa)
    if not ilanlar:
        return None

    satirlar = []
    for i in ilanlar:
        bilgi = harita.get(i["seller_id"] or "", {})
        satirlar.append({
            "Fiyat (TL)": i["price"],
            "Şehir": bilgi.get("city", "?"),
            "Sahaf": i["seller"] or bilgi.get("name", "?"),
            "Kitap": i["title"],
            "Link": i["url"],
        })
    df = pd.DataFrame(satirlar)
    if sehirler:
        df = df[df["Şehir"].isin(sehirler)]
    return df.sort_values("Fiyat (TL)")


def excel(df):
    buf = io.BytesIO()
    df.to_excel(buf, index=False, sheet_name="İlanlar")
    return buf.getvalue()


st.set_page_config(page_title="Sahaf Tarayıcı", page_icon="📚")
st.title("📚 Sahaf Tarayıcı")

kitap = st.text_input("Kitap adı")
sehirler = st.multiselect("Şehir (boş bırakırsan hepsi)", nk.ILLER)
sayfa = st.slider("En fazla sonuç sayfası", 1, 20, 5)

if st.button("Ara", type="primary", use_container_width=True):
    st.session_state.pop("sonuc", None)
    if not kitap.strip():
        st.warning("Kitap adı yaz.")
    else:
        try:
            with st.spinner("Taranıyor... İlk aramada birkaç dakika sürebilir."):
                df = ara(kitap.strip(), sehirler, sayfa)
            if df is None:
                st.error("Hiç ilan okunamadı.")
            elif df.empty:
                st.info("Seçtiğin şehirlerde ilan bulunamadı.")
            else:
                st.session_state["sonuc"] = df
        except SystemExit as e:  # script hata durumunda sys.exit kullanıyor
            st.error(str(e))
        except Exception as e:
            st.error(f"Hata: {e}")

if "sonuc" in st.session_state:
    df = st.session_state["sonuc"]
    st.write(f"{len(df)} ilan")
    st.download_button("Excel indir", excel(df), "sahaf_sonuc.xlsx",
                       use_container_width=True)
    st.dataframe(df, hide_index=True,
                 column_config={"Link": st.column_config.LinkColumn()})
