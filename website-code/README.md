# Diary map

The code of the diary map: the program that runs on the computer, and the website made from it. It holds no diary pages, photos, map data or passwords. Keep this repository private all the same.

- `website/`: the website. `site.js` and `engine.js` run in the visitor's browser, `engine.py` starts the program there, and `door.mjs` and `store.mjs` keep the locked boxes on Netlify.
- `diary-map/`: the program itself. `index.html` is the page you see. The website uses the same files.
- `diary-map/places/`: public lists of place names. Where they come from: LINZ (CC BY 4.0), GeoNames (CC BY 4.0) and OpenStreetMap contributors (ODbL 1.0).

## Run it on a Windows computer

1. Install Python 3.9 or newer from https://www.python.org/downloads/. Nothing else is needed.
2. Download this repository (**Code**, then **Download ZIP**) and extract it.
3. Double-click `Start diary map.bat`. The first start takes a few minutes. The map opens at http://localhost:8080, and is empty.

To bring an existing map, copy the whole `diary-map` folder from the other computer over the one here, on a USB stick. Never put it in this repository.

## Make the website

To make the folder that goes on Netlify, run `py -3 website/build.py`. It makes `website/Drag this folder`.
