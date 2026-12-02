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
- `data/done.json`: welke dagen al volledig opgehaald zijn.
- `update.bat`: hetzelfde ophalen vanaf een pc thuis (alleen nodig als de VRT GitHub blokkeert).

## Zenders

Standaard worden alle VRT-zenders opgehaald: Radio 1, Studio Brussel, MNM, Radio 2, Klara,
De Tijdloze en Radio Bene. Een zender uitzetten: zet bovenaan `vrt_playlists.py` `"actief": False`.

## Website

Per nummer en per zender kun je aanvinken dat het al in je eigen playlist van die zender staat.
Die vinkjes worden in je browser bewaard; met "Back-up downloaden" zet je ze over naar een ander toestel.

## Workflow (tab Actions)

- **VRT radio playlists**: draait vanzelf elke ochtend, of handmatig via Run workflow.
