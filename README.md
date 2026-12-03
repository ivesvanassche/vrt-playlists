# vrt-playlists

Haalt elke dag de playlists van de VRT-radiozenders op via de gids van VRT MAX
en bewaart elk gedraaid nummer. De VRT toont telkens de laatste 7 dagen;
door dagelijks op te halen groeit hier een volledig archief.

## Bestanden

- `vrt_playlists.py`: haalt per zender en per dag de programma's op, en per programma de playlist.
- `queries/`: de vragen die VRT MAX zelf aan de VRT-dienst stelt.
- `data/plays.csv`: elk gedraaid nummer (zender, datum, uur, programma, artiest, titel).
- `data/songs.csv`: per nummer hoeveel keer het gedraaid is, eerste en laatste keer.
- `data/site.json`: compacte versie voor de website.
- `index.html`: de website (GitHub Pages).
- `mijn/playlist.json`: je playlist-vinkjes (aangemaakt door de site zodra je een sleutel koppelt).
- `data/done.json`: welke dagen al volledig opgehaald zijn.
- `update.bat`: hetzelfde ophalen vanaf een pc thuis (alleen nodig als de VRT GitHub blokkeert).

## Zenders

Standaard worden alle VRT-zenders opgehaald: Radio 1, Studio Brussel, MNM, Radio 2, Klara,
De Tijdloze en Radio Bene. Een zender uitzetten: zet bovenaan `vrt_playlists.py` `"actief": False`.

## Website

Per nummer en per zender kun je aanvinken dat het al in je eigen playlist van die zender staat.

Delen tussen toestellen: klik bovenaan de site op "Vinkjes delen" en koppel een GitHub-sleutel (fine-grained token met
alleen "Contents: Read and write" op deze repo). De vinkjes staan dan in `mijn/playlist.json`
en elke pc of gsm die gekoppeld is, ziet dezelfde vinkjes. Zonder sleutel blijven ze in de browser.

De Spotify-knop opent de Spotify-app; in het detailvenster staat ook een link naar de webspeler.

## Workflow (tab Actions)

- **VRT radio playlists**: draait vanzelf elke ochtend, of handmatig via Run workflow.

## Spotify-playlist van je selectie

Knop "Spotify-playlist van deze selectie" naast de teller: maakt van de nummers die je op dat
moment ziet (met je filters) een privé-playlist in je Spotify-account.

Eenmalig nodig: een eigen Spotify-app (Spotify Premium vereist) op developer.spotify.com/dashboard,
met als Redirect URI `https://ivesvanassche.github.io/vrt-playlists/`, gekozen API "Web API", en je
eigen Spotify-account toegevoegd bij User Management. De Client ID van die app vul je één keer in op de site.
Gevonden nummers worden in je browser onthouden, zodat een volgende playlist sneller gaat.

## Hetzelfde nummer, andere schrijfwijze

Nummers worden samengevoegd als ze enkel verschillen in hoofdletters, accenten of leestekens
("Stop The Wedding!" = "Stop The Wedding", "Beyoncé" = "Beyonce", "Feat." = "Feat"), of in een label
zoals "(voxtip)" of "Hottip". De lijst met labels staat bovenaan `vrt_playlists.py` (`LABELS`).
Live-versies en remixes blijven aparte nummers.
