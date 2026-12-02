@echo off
rem Haalt de VRT-playlists op en zet ze op GitHub.
rem Alleen nodig als de VRT de servers van GitHub blokkeert:
rem laat dit dan dagelijks starten door de Windows Taakplanner.
cd /d "%~dp0"
echo. >> update-log.txt
echo === VRT playlists %date% %time% === >> update-log.txt
git pull --rebase >> update-log.txt 2>&1
python -u vrt_playlists.py >> update-log.txt 2>&1
git add data
git diff --cached --quiet || git commit -m "VRT playlists %date%" >> update-log.txt 2>&1
git push >> update-log.txt 2>&1
echo Klaar. Zie update-log.txt voor details.
