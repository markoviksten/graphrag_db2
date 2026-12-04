"""Per-demo presentation config for the Graph Explorer (`/explorer`).

The theme is selected by the LightRAG workspace name, or overridden with the
``EXPLORER_THEME`` environment variable. Unknown workspaces get a neutral theme.
"""

from __future__ import annotations

import os
import zlib
from typing import Any

DEFAULT_TYPE_LABELS: dict[str, str] = {
    "person": "Henkilö",
    "organization": "Organisaatio",
    "event": "Tapahtuma",
    "location": "Paikka",
    "artifact": "Kohde / esine",
    "data": "Data",
    "concept": "Käsite",
    "content": "Sisältö",
    "vehicle": "Ajoneuvo",
    "method": "Menetelmä",
    "other": "Muu",
}

DEFAULT_TYPE_COLORS: dict[str, str] = {
    "person": "#3b82f6",
    "organization": "#22c55e",
    "event": "#f59e0b",
    "location": "#14b8a6",
    "artifact": "#a78bfa",
    "data": "#38bdf8",
    "concept": "#f472b6",
    "content": "#94a3b8",
    "vehicle": "#f87171",
    "method": "#84cc16",
    "other": "#64748b",
}

_GENERIC: dict[str, Any] = {
    "title": "Graafitutkija",
    "subtitle": "Kokonaiskuva useista dokumenteista",
    "domain": "yleinen dokumenttianalyysi",
    "focus": "keskeiset yhteydet, aikajana, riskit ja ristiriidat dokumenttien välillä",
    "placeholder": "Kysy aineistosta, esim. mitä yhteyksiä entiteettien välillä on?",
    "examples": [
        "Mitkä ovat aineiston keskeisimmät entiteetit ja miten ne liittyvät toisiinsa?",
        "Mitä aineistossa tapahtui ja missä järjestyksessä?",
        "Mitkä dokumentit ovat keskenään ristiriidassa?",
    ],
    "type_labels": {},
}

# Approximate map positions for the (fictional) crime-investigation material, which is set in
# Vantaa. First matching rule wins; `skip` rules leave a place without a position.
_VANTAA_GEO: dict[str, Any] = {
    "center": [60.3050, 25.0450],
    "zoom": 12,
    "hints": [
        {"match": ["abc services", "kj kuljetus", "taksipalvelu", "verkkopalvelu", "elektroniikkapantti", "pääkaupunkiseutu", "harmaa pakettiauto"], "skip": True},
        {"match": ["keskusrikosyksikö"], "lat": 60.2955, "lon": 25.0400, "spread": 0.0004,
         "note": "Keskusrikosyksikkö, Vantaa (Tikkurila) – arvio"},
        {"match": ["tikkurila", "kahvila asema"], "lat": 60.2927, "lon": 25.0441, "spread": 0.0004,
         "note": "Tikkurila, Vantaa – arvio"},
        {"match": ["koivukyläntie 18"], "lat": 60.3190, "lon": 25.0540,
         "note": "Koivukyläntie 18, Vantaa – arvio"},
        {"match": ["huoltoasema"], "lat": 60.3215, "lon": 25.0585,
         "note": "Koivukylän huoltoasema – arvio"},
        {"match": ["koivukyläntie", "huoltotie"], "lat": 60.3185, "lon": 25.0545, "spread": 0.0010,
         "note": "Koivukylän varaston lähitiet – arvio"},
        {"match": ["yritysalue"], "lat": 60.3200, "lon": 25.0565, "spread": 0.0006,
         "note": "Koivukylän yritysalue – arvio"},
        {"match": ["varast", "lastaus", "vastaanot", "esittelytila", "henkilöstöparkki", "toimisto", "työasema", "northstar logistics oy"],
         "lat": 60.3195, "lon": 25.0555, "spread": 0.0005,
         "note": "Northstar Logistics Oy:n varasto, Koivukylä (Vantaa) – arvio"},
        {"match": ["koivukylä"], "lat": 60.3180, "lon": 25.0520, "spread": 0.0008,
         "note": "Koivukylä, Vantaa – arvio"},
    ],
}



def _fi(match: str, lat: float, lon: float, note: str) -> dict[str, Any]:
    """Map hint for one Finnish wellbeing area (position of its main city, approximate)."""
    return {"match": [match], "lat": lat, "lon": lon, "note": f"{note} – arvio (alueen keskus)"}


# Approximate positions (regional centre) for Finnish wellbeing services counties. More specific
# names must come before names they contain (e.g. "etelä-pohjanmaan" before "pohjanmaan").
_FINLAND_GEO: dict[str, Any] = {
    "center": [64.5, 26.0],
    "zoom": 5,
    "hints": [
        {"match": ["koko maa", "koko suomi"], "skip": True},
        _fi("etelä-karjalan", 61.058, 28.189, "Etelä-Karjalan hyvinvointialue"),
        _fi("etelä-pohjanmaan", 62.790, 22.840, "Etelä-Pohjanmaan hyvinvointialue"),
        _fi("etelä-savon", 61.688, 27.273, "Etelä-Savon hyvinvointialue"),
        _fi("helsingin", 60.170, 24.941, "Helsingin kaupunki"),
        _fi("itä-uudenmaan", 60.393, 25.665, "Itä-Uudenmaan hyvinvointialue"),
        _fi("kainuun", 64.227, 27.728, "Kainuun hyvinvointialue"),
        _fi("kanta-hämeen", 60.995, 24.464, "Kanta-Hämeen hyvinvointialue"),
        _fi("keski-pohjanmaan", 63.838, 23.131, "Keski-Pohjanmaan hyvinvointialue"),
        _fi("keski-suomen", 62.242, 25.747, "Keski-Suomen hyvinvointialue"),
        _fi("keski-uudenmaan", 60.631, 24.861, "Keski-Uudenmaan hyvinvointialue"),
        _fi("kymenlaakson", 60.466, 26.946, "Kymenlaakson hyvinvointialue"),
        _fi("lapin", 66.503, 25.729, "Lapin hyvinvointialue"),
        _fi("länsi-uudenmaan", 60.205, 24.656, "Länsi-Uudenmaan hyvinvointialue"),
        _fi("pirkanmaan", 61.498, 23.761, "Pirkanmaan hyvinvointialue"),
        _fi("pohjois-karjalan", 62.601, 29.763, "Pohjois-Karjalan hyvinvointialue"),
        _fi("pohjois-pohjanmaan", 65.012, 25.465, "Pohjois-Pohjanmaan hyvinvointialue"),
        _fi("pohjois-savon", 62.892, 27.678, "Pohjois-Savon hyvinvointialue"),
        _fi("päijät-hämeen", 60.983, 25.661, "Päijät-Hämeen hyvinvointialue"),
        _fi("satakunnan", 61.485, 21.797, "Satakunnan hyvinvointialue"),
        _fi("varsinais-suomen", 60.452, 22.267, "Varsinais-Suomen hyvinvointialue"),
        _fi("vantaan ja keravan", 60.294, 25.041, "Vantaan ja Keravan hyvinvointialue"),
        _fi("pohjanmaan", 63.096, 21.616, "Pohjanmaan hyvinvointialue"),
        _fi("ahvenanmaa", 60.097, 19.935, "Ahvenanmaa"),
    ],
}

THEMES: dict[str, dict[str, Any]] = {
    "": {
        "geo": _VANTAA_GEO,
        "max_nodes": 400,
        "title": "Rikostutkinta – Northstar Logistics",
        "subtitle": "45 lähdedokumenttia: lausunnot, lokit, tekniset havainnot ja tutkintahypoteesit",
        "domain": "rikostutkinta (kuvitteellinen harjoitusaineisto)",
        "focus": (
            "henkilöiden ja yritysten väliset yhteydet, rahavirrat, tapahtumien aikajärjestys "
            "sekä ristiriidat lausuntojen, lokien ja teknisten havaintojen välillä"
        ),
        "placeholder": "Kysy aineistosta, esim. mitä yhteyksiä Mika Laineen ja Jari Korhosen välillä on?",
        "examples": [
            "Mitä yhteyksiä Mika Laineen ja Jari Korhosen välillä on kaikissa dokumenteissa?",
            "Mitä tapahtui 14.10.2026 ja kuka oli paikalla?",
            "Mitkä lausunnot ovat ristiriidassa teknisten havaintojen kanssa?",
            "Mikä on ABC Services Oy:n rooli tapauksessa?",
            "Mitä tutkintahypoteesit A, B ja C väittävät ja mikä näyttö tukee kutakin?",
            "Mitkä tutkinnan avoimet kysymykset ja tietopyynnöt ovat vielä ratkaisematta?",
            "Mitkä tiedot ovat vain tarkistamattomia vihjeitä tai luonnoksia eivätkä vahvistettuja havaintoja?",
            "Kuka käytti kulkutunnistetta ja avainta 14.10.2026 ja mistä se nähdään lokeista?",
        ],
        "type_labels": {
            "artifact": "Esine / laite",
            "data": "Tieto / data",
            "content": "Dokumentti / sisältö",
            "creature": "Muu (tunnistamaton)",
            "method": "Menetelmä",
        },
    },
    "demo1": {
        "title": "Kunnossapito – P4-tuotantolinja",
        "subtitle": "Vikatilanteiden juurisyyanalyysi usealta dokumentilta",
        "domain": "teollisuuden kunnossapito ja vikatilanteiden selvittäminen (kuvitteellinen aineisto)",
        "focus": (
            "vian syy-seuraussuhteet, toistuvat viat, huoltovälien poikkeamat, mittaus- ja lokihavainnot "
            "sekä ristiriidat eri lähteiden välillä"
        ),
        "placeholder": "Kysy aineistosta, esim. mikä aiheutti P4-linjan pysähtymisen?",
        "examples": [
            "Mikä aiheutti P4-linjan pysähtymisen 4.8.2026?",
            "Onko P-204-pumpun vioissa toistuva kaava aiemman häiriön kanssa?",
            "Mitkä huollot tehtiin suositusväliä myöhemmin?",
            "Mitä NordHydron tekninen tiedote kertoo pumpusta?",
        ],
        "type_labels": {
            "artifact": "Laite / komponentti",
            "data": "Mittaus / data",
            "event": "Häiriö / tapahtuma",
            "concept": "Vikamekanismi / käsite",
        },
    },
    "demo2": {
        "geo": _FINLAND_GEO,
        "max_nodes": 400,
        "title": "Mielenterveys – THL Sotkanet -tilastot",
        "subtitle": "Mielenterveyden tilastoindikaattorit hyvinvointialueittain ja ikäryhmittäin (2019–2025)",
        "domain": "mielenterveyden tilastotiedot: THL:n Sotkanet-indikaattorit hyvinvointialueittain (julkinen lähde)",
        "focus": (
            "indikaattoreiden arvot ja kehitys vuosittain, alueiden väliset erot ja poikkeamat koko maahan verrattuna, "
            "ikäryhmäkohtaiset erot, psykiatrisen hoidon ja palvelujen käyttö sekä lääke- ja etuuskorvaukset; "
            "tilastot kuvaavat väestötasoa, eivät yksittäisiä henkilöitä"
        ),
        "placeholder": "Kysy tilastoista, esim. missä hyvinvointialueissa mielenterveysindeksi on heikoin?",
        "examples": [
            "Millä hyvinvointialueilla mielenterveysindeksi on heikoin ja vahvin ja miten ne eroavat koko maasta?",
            "Miten psykiatrian laitoshoidon hoitojaksot 1 000 asukasta kohti ovat kehittyneet vuosina 2021–2025?",
            "Miten depressiolääkkeistä korvausta saaneiden osuus eroaa ikäryhmittäin (0–12, 13–17, 18–24, 25–64)?",
            "Mitkä alueet poikkeavat eniten koko maan tasosta mielenterveyden häiriöiden sairaalahoidossa?",
            "Miten itsemurhakuolleisuus (20–64-vuotiaat ja EU-vakioitu) vaihtelee alueittain?",
            "Mitä eroa on perusterveydenhuollon ja erikoissairaanhoidon mielenterveyskäynneillä?",
            "Millä alueilla nuorten (13–24-vuotiaiden) mielenterveyspalvelujen käyttö on yleisintä?",
            "Mitkä indikaattorit kertovat ahdistusoireilusta ja millaisia arvoja niillä on?",
        ],
        "type_labels": {
            "organization": "Hyvinvointialue / organisaatio",
            "location": "Alue",
            "concept": "Indikaattori / käsite",
            "data": "Tilasto / mittari",
            "content": "Tietolähde / dokumentti",
            "event": "Vuosi / jakso",
        },
    },
    "demo3": {
        "title": "Tietoturvapoikkeama – NordVale Oy",
        "subtitle": "Hyökkäyksen etenemisen ja vaikutusten analyysi",
        "domain": "kyberturvallisuus ja tietoturvapoikkeamien analysointi (kuvitteellinen aineisto)",
        "focus": (
            "hyökkäyksen eteneminen, vaarantuneet tilit ja järjestelmät, havaintolähteiden väliset ristiriidat, "
            "kontrollien puutteet ja korjaavat toimet"
        ),
        "placeholder": "Kysy aineistosta, esim. miten hyökkäys eteni 12.10.2026?",
        "examples": [
            "Miten hyökkäys eteni 12.10.2026 vaihe vaiheelta?",
            "Mitkä tilit ja järjestelmät vaarantuivat?",
            "Miksi monivaiheinen tunnistautuminen (MFA) ei estänyt kirjautumista?",
            "Mitä korjaavia toimia tehtiin ja mitä jäi tekemättä?",
        ],
        "type_labels": {
            "artifact": "Järjestelmä / laite",
            "data": "Loki / data",
            "person": "Käyttäjä / henkilö",
            "event": "Tapahtuma / hälytys",
        },
    },
    "demo4": {
        "title": "Venäläinen taktiikka – ATP 7-100.1",
        "max_nodes": 600,
        "subtitle": "Yhdysvaltain armeijan julkinen käsikirja (helmikuu 2024) venäläisten maavoimien taktiikasta",
        "domain": "sotilaallinen doktriini: venäläisten maavoimien yksiköt, taktiikka ja asejärjestelmät (julkinen lähde)",
        "focus": (
            "yksikkörakenteet ja komentosuhteet, hyökkäys- ja puolustustaktiikka, tulenkäyttö, "
            "ilmatorjunta, tiedustelu ja elektroninen sodankäynti, johtaminen sekä huolto"
        ),
        "placeholder": "Kysy käsikirjasta, esim. miten venäläinen joukko valmistelee hyökkäyksen?",
        "examples": [
            "Miten venäläiset maavoimat (SV) on organisoitu: prikaati, pataljoona ja divisioona?",
            "Mikä on Covering Force-, Forward Detachment- ja Main Body -osien rooli hyökkäyksessä?",
            "Miten tiedustelu (Reconnaissance) ja elektroninen sodankäynti (REB) tukevat taistelua?",
            "Miten ilmatorjunta (Air Defense, IADS) ja ilmavoimat (VKS) liittyvät maavoimien toimintaan?",
            "Mitä ovat Raid Subunit, Assault Group ja Ambush ja miten niitä käytetään?",
            "Mikä on RHBZ-joukkojen ja huollon (MTO) rooli ja mitä heikkouksia käsikirja tunnistaa?",
        ],
        "type_labels": {
            "organization": "Yksikkö / organisaatio",
            "artifact": "Asejärjestelmä / kalusto",
            "concept": "Doktriini / käsite",
            "method": "Taktiikka / menetelmä",
            "event": "Taistelutehtävä / vaihe",
            "location": "Alue / maasto",
        },
    },
}


def locate_place(geo: dict[str, Any], place: dict[str, Any]) -> dict[str, Any]:
    """Return ``place`` with a theme-defined approximate position when it has none.

    Positions come from the theme's ``geo.hints`` (first match on the lowercase name wins) and
    are flagged ``estimated``; the same place always gets the same offset.
    """
    if place.get("lat") is not None and place.get("lon") is not None:
        return place
    name = str(place.get("name") or "").lower()
    for h in geo.get("hints", []):
        if not any(m in name for m in h["match"]):
            continue
        if h.get("skip"):
            return place
        lat, lon, spread = h["lat"], h["lon"], h.get("spread", 0)
        if spread:
            hv = zlib.crc32(name.encode("utf-8"))
            lat += ((hv & 0xFFFF) / 65535 - 0.5) * spread
            lon += (((hv >> 16) & 0xFFFF) / 65535 - 0.5) * spread * 2
        return {
            **place,
            "lat": round(lat, 6),
            "lon": round(lon, 6),
            "estimated": True,
            "geo_note": h.get("note", "Sijainti on arvio"),
        }
    return place


def resolve_theme(workspace: str) -> dict[str, Any]:
    """Return the merged theme for a workspace (or ``EXPLORER_THEME``)."""
    key = os.environ.get("EXPLORER_THEME", workspace or "")
    theme = {**_GENERIC, **THEMES.get(key, {})}
    labels = {**DEFAULT_TYPE_LABELS, **theme.get("type_labels", {})}
    title = os.environ.get("EXPLORER_TITLE")
    if title:
        theme["title"] = title
    theme["type_labels"] = labels
    theme["type_colors"] = dict(DEFAULT_TYPE_COLORS)
    theme["key"] = key
    return theme
