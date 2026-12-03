#!/usr/bin/env python3
"""Genres opzoeken via Deezer (gratis, zonder sleutel).

Deezer kent genres per album ("Pop", "Rock", "Dance", "Rap/Hip Hop", ...).
Een nummer krijgt de genres van het album waarop Deezer het vindt; een album zijn eigen genres.
Alles wordt onthouden in data/genres.json, zodat elke titel maar één keer opgezocht wordt.

Gebruik vanuit een ander script:
    from genres import Genres
    g = Genres(Path("data/genres.json"))
    g.vul([("Dua Lipa", "Go Easy", "nummer"), ("Adele", "25", "album")], max_nieuw=1500)
    g.voor("Dua Lipa", "Go Easy", "nummer")   # -> ["Pop"]
"""
import datetime
import json
import re
import time
import unicodedata
from pathlib import Path

import requests

API = "https://api.deezer.com"
PAUZE = 0.12                 # Deezer laat ongeveer 50 vragen per 5 seconden toe
OPNIEUW_NA_DAGEN = 60        # niet gevonden: na zoveel dagen opnieuw proberen

# Deezer-genres in het Nederlands (wat hier niet staat, blijft zoals Deezer het noemt)
VERTAAL = {
    "Alternative": "Alternatief", "Classical": "Klassiek", "Films/Games": "Film & games",
    "Kids": "Kinderen", "Latin Music": "Latin", "Soul & Funk": "Soul & funk",
    "Rap/Hip Hop": "Hiphop", "African Music": "Afrikaans", "Asian Music": "Aziatisch",
    "Brazilian Music": "Braziliaans", "Indian Music": "Indiaas", "Christian": "Christelijk",
    "Traditional Mexicano": "Mexicaans", "Electro": "Electro", "Dance": "Dance",
}
GEEN_ARTIEST = re.compile(r"^(various( artists)?|verschillende artiesten|diverse artiesten|diverse|va|"
                          r"soundtrack|original soundtrack|ost|original (motion picture )?(game )?soundtrack|"
                          r"compilation|compilatie|cast|original cast|artistes divers)$", re.I)
_GAST = re.compile(r"\s+(?:feat\.?|ft\.?|featuring|with)\s+.*$", re.I)


def vergelijkbaar(x: str) -> str:
    x = unicodedata.normalize("NFKD", x or "")
    x = "".join(c for c in x if not unicodedata.combining(c)).casefold()
    x = re.sub(r"['’‘`´]", "", x)
    x = re.sub(r"[^\w\s]|_", " ", x)
    return re.sub(r"\s+", " ", x).strip()


def hoofdartiest(a: str) -> str:
    return _GAST.sub("", a or "").strip()


def zonder_haakjes(s: str) -> str:
    return re.sub(r"\s*[(\[][^)\]]*[)\]]\s*", " ", s or "").replace('"', "").strip()


class Genres:
    def __init__(self, pad: Path):
        self.pad = Path(pad)
        d = json.loads(self.pad.read_text(encoding="utf-8")) if self.pad.exists() else {}
        self.titels: dict = d.get("titels", {})    # "soort\tartiest\ttitel" -> {"g": [...], "d": datum}
        self.albums: dict = d.get("albums", {})    # Deezer-album-id -> [genres]
        self.sessie = requests.Session()
        self.sessie.headers["User-Agent"] = "genres-ophalen (persoonlijk project)"
        self.vragen = 0
        self.mislukt_op_rij = 0

    # ---------- opslaan ----------
    @staticmethod
    def sleutel(artiest: str, titel: str, soort: str) -> str:
        return f"{soort}\t{vergelijkbaar(hoofdartiest(artiest))}\t{vergelijkbaar(titel)}"

    def bewaar(self) -> None:
        self.pad.parent.mkdir(parents=True, exist_ok=True)
        self.pad.write_text(json.dumps({"titels": self.titels, "albums": self.albums},
                                       ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")

    def voor(self, artiest: str, titel: str, soort: str) -> list[str]:
        return (self.titels.get(self.sleutel(artiest, titel, soort)) or {}).get("g", [])

    # ---------- Deezer ----------
    def _get(self, pad: str, **params) -> dict:
        for poging in range(5):
            time.sleep(PAUZE)
            self.vragen += 1
            try:
                r = self.sessie.get(API + pad, params=params, timeout=30)
                j = r.json() if r.status_code == 200 else None
            except (requests.RequestException, ValueError):
                j = None
            if j is None:                          # Deezer niet bereikbaar of geblokkeerd
                self.mislukt_op_rij += 1
                if self.mislukt_op_rij >= 8:
                    raise RuntimeError("Deezer is niet bereikbaar")
            else:
                self.mislukt_op_rij = 0
            err = j.get("error") if isinstance(j, dict) else None
            if j and not err:
                return j
            if j is not None and not err:          # leeg antwoord: niets gevonden
                return {}
            if err and err.get("code") == 800:      # "no data": bestaat niet
                return {}
            time.sleep(5 * (poging + 1))           # quotum of tijdelijke fout: even wachten
        return {}

    def _album_genres(self, album_id) -> list[str]:
        k = str(album_id)
        if k not in self.albums:
            a = self._get(f"/album/{album_id}")
            namen = [g.get("name", "") for g in ((a.get("genres") or {}).get("data") or [])]
            self.albums[k] = [VERTAAL.get(n, n) for n in namen if n]
        return self.albums[k]

    def _zoek_nummer(self, artiest: str, titel: str):
        a, t = zonder_haakjes(hoofdartiest(artiest)), zonder_haakjes(titel)
        for q in (f'artist:"{a}" track:"{t}"', f"{a} {t}"):
            res = (self._get("/search/track", q=q, limit=5).get("data") or [])
            if not res:
                continue
            doel = vergelijkbaar(a)
            beste = next((x for x in res if doel and doel in vergelijkbaar((x.get("artist") or {}).get("name", ""))), res[0])
            return (beste.get("album") or {}).get("id")
        return None

    def _zoek_album(self, artiest: str, titel: str):
        geen = bool(GEEN_ARTIEST.match((artiest or "").strip()))
        a, t = zonder_haakjes(hoofdartiest(artiest)), zonder_haakjes(titel)
        vragen = [f'album:"{t}"'] if geen else [f'artist:"{a}" album:"{t}"', f"{a} {t}", f'album:"{t}"']
        doel_t, doel_a = vergelijkbaar(t), vergelijkbaar(a)

        def score(x):
            naam = vergelijkbaar(zonder_haakjes(x.get("title", "")))
            p = 6 if naam == doel_t else 3 if (doel_t and (doel_t in naam or naam in doel_t)) else 0
            if (x.get("record_type") or "").lower() in ("album", "compile"):
                p += 4
            if not geen and doel_a and doel_a in vergelijkbaar((x.get("artist") or {}).get("name", "")):
                p += 3
            return p + min(x.get("nb_tracks") or 0, 40) / 100

        beste = None
        for q in vragen:
            res = self._get("/search/album", q=q, limit=10).get("data") or []
            if res:
                kand = max(res, key=score)
                if beste is None or score(kand) > score(beste):
                    beste = kand
                if score(beste) >= 10:
                    break
        return beste.get("id") if beste else None

    # ---------- aanvullen ----------
    def vul(self, lijst, max_nieuw: int = 1500, bewaar_elke: int = 200) -> int:
        """lijst: (artiest, titel, soort) met soort "nummer" of "album", belangrijkste eerst.
        Zoekt titels op die nog niet gekend zijn (of lang geleden niet gevonden). max_nieuw=0: geen maximum."""
        vandaag = datetime.date.today()

        def nodig(k):
            oud = self.titels.get(k)
            return not (oud and (oud.get("g") or (vandaag - datetime.date.fromisoformat(oud.get("d", "2000-01-01"))).days < OPNIEUW_NA_DAGEN))

        uniek, gezien = [], set()
        for artiest, titel, soort in lijst:
            k = self.sleutel(artiest, titel, soort)
            if k not in gezien:
                gezien.add(k)
                if nodig(k):
                    uniek.append((k, artiest, titel, soort))
        te_doen = min(len(uniek), max_nieuw) if max_nieuw else len(uniek)
        print(f"Genres opzoeken bij Deezer: {len(uniek)} titels zonder genre, deze keer {te_doen}"
              f" (ongeveer {max(1, round(te_doen * 0.4 / 60))} minuten)…", flush=True)
        gedaan = 0
        for k, artiest, titel, soort in uniek:
            if max_nieuw and gedaan >= max_nieuw:
                break
            try:
                album_id = self._zoek_album(artiest, titel) if soort == "album" else self._zoek_nummer(artiest, titel)
                g = self._album_genres(album_id) if album_id else []
            except RuntimeError as e:              # stoppen zonder deze titel als "niet gevonden" te onthouden
                self.bewaar()
                print(f"Genres: gestopt na {gedaan} titels: {e}. Volgende keer verder.")
                return gedaan
            self.titels[k] = {"g": g, "d": vandaag.isoformat()}
            gedaan += 1
            if gedaan == 25:
                print(f"  genres: de eerste 25 titels zijn gelukt, Deezer werkt.", flush=True)
            if gedaan % bewaar_elke == 0:
                self.bewaar()
                print(f"  genres: {gedaan} van {len(uniek)} titels opgezocht…", flush=True)
        self.bewaar()
        print(f"Genres: {gedaan} titels opgezocht ({self.vragen} vragen aan Deezer); nog {len(uniek) - gedaan} te doen.")
        return gedaan
