# Diary map website

The diary map as a website that needs neither the PC nor the Pi to be on. It runs on Netlify's Free plan.
The code only: no diary, map or password is kept with it.

## How it works

- The same program runs inside your web browser. New photos and documents are read there, not on Netlify.
- Everything is locked (encrypted) with your password before it leaves the browser. Netlify stores the locked copy and cannot read it.
  It does hand out the page that does the locking, so you still trust it not to tamper with that page.
- What Netlify can see: that you have a site, how big the stored files are, when you use it, and your internet address.
- Map tiles still come from OpenStreetMap, which sees which area of the map you look at.
- The program files come from unpkg.com and jsdelivr.net, which see that somebody opened a page using them. They get none of your diary.
- **Nobody can reset the password.** Write it down, and keep the diary map on the PC as well.
- Your original photos are not stored there. A smaller copy of each page is.

## Set it up (once)

1. Sign in at https://app.netlify.com. Stay on the Free plan.
2. Open https://app.netlify.com/drop while signed in and drag in the folder called `Drag this folder` (the whole folder, not what is inside it).
   Netlify builds it, which takes a minute or two.
3. Open the project. Under **Logs & metrics > Functions** there should be one called `store`. If there is none, the storage part was not built:
   stop here and tell Claude, because it then has to be sent with Netlify's own program instead.
4. New sites start private: only you, signed in to Netlify, can open the address. Leave it that way.
   The name Netlify picked gives nothing away. If you change it, choose one that doesn't either.
5. Open the site's address straight away and choose a password. The first person to open it sets the password, so don't leave this for later.
6. On the PC, close the `Start diary map` window. On the website open **Move or copy the map**, click **Bring in the map from this computer**,
   and choose the folder `diary-map`. Keep the page open until it says it is done. If it stops, do it again: it carries on.

Names of buttons on Netlify change now and then, so they may differ a little.

## What the Free plan allows (checked 26 December 2026)

- 300 credits each month, with no charge ever. Putting a new version online uses 15. Sending out 1 GB uses 20.
- If the credits run out, Netlify pauses the site until the next month. Your PC copy keeps working.
- Netlify's help pages give no storage limit for the Free plan.
- The Free plan has no password page of its own. The one you see is part of this program.

## Using it

- **Add files** takes a whole batch. They are read five at a time and saved after every five. Keep the page open.
- Handwriting can't be read by the website. Those pages wait under **Check pages** for you to type. If Claude types them, choose
  **Typed text** next to Add files and add the `.txt` files. Each is named after its photo.
- HEIC photos open only in Safari. `.doc` and `.rtf` files need saving as docx or PDF first.
- The website and the PC are separate copies. Bringing the map in again replaces the one on the website.
- Erasing removes the page, its picture and all that came from it.
- **Download a copy of my map** saves an unlocked `diary.db` on your device.

## For whoever works on this

- `py -3 build.py` remakes `Drag this folder` from `diary-map` and the files here. To update the site, open the project's **Deploys** page
  and drag the folder again, then check that `store` is still under Functions. Netlify's help pages disagree on whether that second drop is built.
- `door.mjs` is all that runs at Netlify; `store.mjs` connects it to Netlify Blobs. `site/` in the folder is what visitors get.
- `py -3 try_site.py` runs it on this computer only, at http://localhost:8099, with a stand-in for Netlify's storage.
