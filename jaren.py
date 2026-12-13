#!/usr/bin/env python3
"""Releasejaar per nummer opzoeken via MusicBrainz (gratis, zonder sleutel).

MusicBrainz kent per opname de datum van de eerste uitgave ("first-release-date").
Per nummer nemen we het vroegste jaar van alle opnames van dezelfde artiest met dezelfde titel:
zo telt de originele single, en niet een latere verzamelaar, remaster of live-versie.
Alles wordt onthouden in data/jaren.json, zodat elk nummer maar één keer opgezocht wordt.

Gebruik:
    from jaren import Jaren
    j = Jaren(Path("data/jaren.json"))
    j.vul([("The Pretenders", "Don't Get Me Wrong")], max_nieuw=1200)
    j.voor("The Pretenders", "Don't Get Me Wrong")   # -> 1986
"""
import datetime
import json
import re
import time
from pathlib import Path

import requests

from genres import hoofdartiest, vergelijkbaar, zonder_haakjes

API = "https://musicbrainz.org/ws/2/recording/"
PAUZE = 1.1                  # MusicBrainz laat 1 vraag per seconde toe
OPNIEUW_NA_DAGEN = 60        # niet gevonden: na zoveel dagen opnieuw proberen
_LUCENE = re.compile(r'([+\-&|!(){}\[\]^"~*?:\\/])')


def _esc(s: str) -> str:
    return _LUCENE.sub(r"\\\1", s)


class Jaren:
    def __init__(self, pad: Path):
        self.pad = Path(pad)
        self.titels: dict = json.loads(self.pad.read_text(encoding="utf-8")) if self.pad.exists() else {}
        self.sessie = requests.Session()
        self.sessie.headers["User-Agent"] = "vrt-playlists/1.0 (persoonlijk project; https://github.com/ivesvanassche/vrt-playlists)"
        self.sessie.headers["Accept"] = "application/json"
        self.vragen = 0
        self.mislukt_op_rij = 0

    @staticmethod
    def sleutel(artiest: str, titel: str) -> str:
        return f"{vergelijkbaar(hoofdartiest(artiest))}\t{vergelijkbaar(titel)}"

    def bewaar(self) -> None:
        self.pad.parent.mkdir(parents=True, exist_ok=True)
        self.pad.write_text(json.dumps(self.titels, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
                            encoding="utf-8")

    def voor(self, artiest: str, titel: str) -> int | None:
        return (self.titels.get(self.sleutel(artiest, titel)) or {}).get("j")

    # ---------- MusicBrainz ----------
    def _get(self, **params) -> dict:
        for poging in range(5):
            time.sleep(PAUZE)
            self.vragen += 1
            try:
                r = self.sessie.get(API, params={**params, "fmt": "json"}, timeout=30)
                if r.status_code == 200:
                    self.mislukt_op_rij = 0
                    return r.json()
            except (requests.RequestException, ValueError):
                pass
            self.mislukt_op_rij += 1
            if self.mislukt_op_rij >= 8:
                raise RuntimeError("MusicBrainz is niet bereikbaar")
            time.sleep(3 * (poging + 1))           # te snel (503) of tijdelijke fout: even wachten
        return {}

    def _zoek(self, artiest: str, titel: str) -> int | None:
        a, t = zonder_haakjes(hoofdartiest(artiest)), zonder_haakjes(titel)
        doel_a, doel_t = vergelijkbaar(a), vergelijkbaar(t)
        doel_a = re.sub(r"^the ", "", doel_a)       # "The Pretenders" = "Pretenders"
        if not doel_a or not doel_t:
            return None
        res = self._get(query=f'recording:"{_esc(t)}" AND artist:({_esc(a)})', limit=50).get("recordings") or []
        jaren = []
        for r in res:
            if vergelijkbaar(zonder_haakjes(r.get("title", ""))) != doel_t:
                continue
            credits = r.get("artist-credit") or []
            namen = [vergelijkbaar("".join((c.get("name") or "") + (c.get("joinphrase") or "") for c in credits))]
            namen += [vergelijkbaar(n) for c in credits for n in (c.get("name"), (c.get("artist") or {}).get("name")) if n]
            if not any(doel_a in n for n in namen):
                continue
            d = (r.get("first-release-date") or "")[:4]
            if d.isdigit() and 1900 <= int(d) <= datetime.date.today().year + 1:
                jaren.append(int(d))
        return min(jaren) if jaren else None

    # ---------- aanvullen ----------
    def vul(self, lijst, max_nieuw: int = 1200, bewaar_elke: int = 200, max_minuten: float = 15) -> int:
        """lijst: (artiest, titel), belangrijkste eerst. max_nieuw=0: geen maximum.
        max_minuten: stoppen na zoveel minuten (MusicBrainz is vanuit GitHub soms erg traag); 0 = geen limiet."""
        einde = time.monotonic() + max_minuten * 60 if max_minuten else None
        vandaag = datetime.date.today()

        def nodig(k):
            oud = self.titels.get(k)
            return not (oud and (oud.get("j") or (vandaag - datetime.date.fromisoformat(oud.get("d", "2000-01-01"))).days < OPNIEUW_NA_DAGEN))

        uniek, gezien = [], set()
        for artiest, titel in lijst:
            k = self.sleutel(artiest, titel)
            if k not in gezien:
                gezien.add(k)
                if nodig(k):
                    uniek.append((k, artiest, titel))
        te_doen = min(len(uniek), max_nieuw) if max_nieuw else len(uniek)
        print(f"Releasejaren opzoeken bij MusicBrainz: {len(uniek)} nummers zonder jaar, deze keer {te_doen}"
              f" (ongeveer {max(1, round(te_doen * 1.2 / 60))} minuten)…", flush=True)
        gedaan = gevonden = 0
        for k, artiest, titel in uniek[:te_doen]:
            if einde and time.monotonic() > einde:
                print(f"Releasejaren: tijdslimiet van {max_minuten:g} minuten bereikt na {gedaan} nummers. Volgende keer verder.")
                break
            try:
                j = self._zoek(artiest, titel)
            except RuntimeError as e:              # stoppen zonder dit nummer als "niet gevonden" te onthouden
                self.bewaar()
                print(f"Releasejaren: gestopt na {gedaan} nummers: {e}. Volgende keer verder.")
                return gedaan
            self.titels[k] = {"j": j, "d": vandaag.isoformat()} if j else {"d": vandaag.isoformat()}
            gedaan += 1
            gevonden += bool(j)
            if gedaan % bewaar_elke == 0:
                self.bewaar()
                print(f"  releasejaren: {gedaan} van {te_doen} opgezocht ({gevonden} gevonden)…", flush=True)
        self.bewaar()
        print(f"Releasejaren: {gedaan} nummers opgezocht, {gevonden} met jaar; nog {len(uniek) - gedaan} te doen.")
        return gedaan
