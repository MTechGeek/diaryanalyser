# Diary map

Turns a folder of diary pages, documents, photos and rides into an interactive map, and shows the courses and skills they mention at the place they belong to. Runs on this PC with Python 3.9 or newer and nothing extra to install, or on a Raspberry Pi.

## Use it

1. Put files in `Diary files`, next to this folder. Subfolders are fine.
   - `Diary pages`: pictures here are always treated as writing.
   - `Photos`: pictures here are always treated as photos.
   - Anywhere else, the program decides, and you can switch it.
2. Double-click `Start diary map.bat`. The map opens at http://localhost:8080.
3. New files are read by themselves within a few seconds while the map is open, and the page says what happened to each one. **Read new files** looks again straight away.
4. Press **Check pages** to correct what the computer read, beside a picture of each page.

Or press **Add files** on the map, which copies files into that folder and reads them.

Your original files are never changed.

## Adding a folder from anywhere

Press **Add a folder** and choose any folder on the PC. The map looks through it and every folder inside it, and says how many files it can read, what it will pass over and about how long it will take, before it starts.

- The files are read where they are. Nothing is copied, moved or changed, and new files put in the folder later are read by themselves.
- If the folder holds photos of diary pages, choose **Pages of my writing**. Otherwise a page of handwriting may be taken for an ordinary photo. A folder with diary or journal in its name, such as `2018 19 Diary`, counts as writing, and one with photos in its name as photos.
- If a whole folder was taken the wrong way, press **These are diary pages, not photos** beside it (or the other way round). Nothing is read again.
- **Stop reading** stops after the few files being read. **Read new files** carries on.
- **Stop using** beside a folder leaves it alone from then on. You choose whether to keep or erase what it added.
- Passed over: kinds of file it cannot read, empty files, hidden folders, folders that belong to Windows or programs, pictures under 8 KB such as icons, and OneDrive files that are only online. A whole drive cannot be added.
- About 2 seconds and 1 MB for each picture. Typed documents are much quicker.

On the Pi and the website, **Add a folder** sends the files instead, because the browser cannot read a folder in place. There, add the folder again for new files.

## Erasing folders, or taking them off the map

Press **Erase folders**, beside **Read new files**. It lists every folder and subfolder.

**Erase files too** beside a subfolder sends that folder and all its files to the Recycle Bin, with any writing Claude typed from them, and takes everything that came only from them off the map. **Erase every folder, files too** does the whole `Diary files` folder. Both work only in `Diary files`, never in a folder you added from somewhere else, and both ask you to confirm. Files you restore from the Recycle Bin are read again by themselves. On the Pi, which has no Recycle Bin, the files go to a folder called `Erased files` next to `Diary files`.

**Take off the map** beside one removes everything that came only from it and the folders inside it, and **Take every folder off the map** does all of them. Each asks you to confirm first.

- Taking a folder off the map never deletes or changes your own files. This is different from **Erase** on a document, which also deletes its file from `Diary files`.
- The folder stays off, and new files put in it are left out, until you press **Use again**. That reads the files again, which takes as long as the first time. Corrections you made on the map to those files do not come back. Pages Claude typed do.
- What another file also says stays, and so do things you added by hand. A file sent with **Add files** is read even if its folder is off.
- On the website there are no folders to look in, so to use the files again you add them again.

## Which week a page is from

Diary pages photographed within a minute of each other are taken as one week of writing, but only when all of them have been read or typed in and no written dates or weekday headings run past a week. If one of them has a date, undated writing on the others gets that week, marked as a guess. Otherwise the pages are listed under **Pages photographed together** for you to set. **Some time that week** beside any entry sets one page.

## The six views

**Documents** comes first: every page, picture and document once. Open one to see its places, food, culture and things learned, its text with each of them marked, and only its own markers on the map. **Places**, **Food**, **Culture**, **Learned** and **Contributed** then list each kind from everything.

On the map, small numbers beside a place show food (orange), culture (pink), things learned (green) and what you contributed (olive). A briefcase is a workplace, club or school. A dashed outline means it was only mentioned.

- **Food**: dishes and drinks in `food.txt`. "Ate pasta" or "had hotpot" counts as something you had. "Not enough time to make smoothies" is only a mention. Food in a photo is found only if its name is written there.
- **Culture**: something counts as watched, heard, read or attended only if you wrote that you did it. You can correct either with one click.
- **Places to eat**: going to a restaurant, cafe, takeaway, bakery, pub or bar counts as a meal there, marked **Assumed**, unless you wrote that you didn't eat, it was closed, or you only passed it. Press **Only mentioned** on a meal that is wrong.
- Where the writing does not say where you ate, the place is a guess, and its box says why.

## Homes and flights

**Homes** lists where you have lived. After each day with a place in it, the map takes you back to your home, unless you wrote that you stayed elsewhere, or you were more than 100 km away. "Moved to ..." or "my flat on ..." in a new page adds a home by itself. A street has to be placed on the map once. The newest home is used from the day you moved.

A flight is drawn when you write something like "the Rome to Paris flight" or "flew from Rome to Paris". Flights only booked are left out. Something watched "on the plane" goes on that flight.

## Days, and pages that follow each other

Day names in the writing, such as "On Monday", set the day of what follows, shown as "About 23 November". On an undated or approximate page you can choose **This page comes straight after** another one. Its days then carry on from that page, and change if that page's date changes. When you add a page, the map asks whether it comes just before a page with an approximate date.

## Visits over time

**Play my visits over time** travels from place to place in date order, with the date and distance at the top. The distance is in straight lines, not the roads you took. **Full screen** hides everything but the map, which suits recording it as a video.

- A solid line means the dates give the order. A dashed line means only the day or week is known, so the order is a guess: as written in the diary, then the nearest check-in next.
- Dates are marked under the slider. Click one to jump there.
- **Play** chooses what to travel through: places, food, culture, things learned or contributions.
- **See and correct the page** on the caption opens the page a stop came from, with buttons to correct it.
- The line stops where nothing was found for over 30 days (90 for food, culture and things learned), and the caption says so. **New line each month** also starts it again every month.
- Places you were planning to go to, or were remembering, are not visits. Click one to see which it is, and change it if it is wrong.
- Where a page looks back over a long drive, its places go in the order of the shortest way.
- Films and shows with no place named go in the town you were most likely in, marked **Assumed**.
- The person marker is you, and turns into a plane on a flight. Untick **Show my travel line** to see only the marker.
- A **?** marks a place that still needs checking.
- Places with no date and places only mentioned are left out, and the panel says how many. A city is skipped on a day that names somewhere in it.
- **as: Busy and quiet places** steps through weeks, months or years instead, with bigger, darker circles for more visits.
- The From and To dates apply here too.

## Learned and Culture

**Learned** lists, from every diary page, document and readable photo:

- **Course codes**, such as ENEL445. A course goes to the place its subject is set to. ENEL starts at the University of Canterbury. Move one ENEL course and they all move.
- **Subjects listed in `skills.txt`**. Open that file to add or remove some, then restart the map.
- **Phrases** such as "learned to ...", "learned about ...", "took me through ...", "went to see ..." and "my first ever ...".
- **Other ways of saying it**: something done "for the first time", "got the hang of ...", "realised I had to ...", "practised ...", "invented ...", lessons and tuition, awards and badges, and the topics of each day of a workshop or course.

**Culture** lists films, music, books, shows and channels named beside a word such as "film", "concert", "watched" or "listened to", and anything in `culture.txt`. It cannot recognise a title with no such word near it, so add those with **Add one**.

A skill goes to the place named just before it that day. A document with no date only uses its courses and any university it names. These are topics the writing mentions, not proof of learning, so each is a suggestion until you press **Keep it**. You can also move, remove or add skills.

## Contributed, and workplaces

**Contributed** lists what you did for other people, and what you did where you worked, volunteered or studied. It looks for things you say you did yourself, such as "I helped set up", "volunteered at", "gave a talk" or "made a shelf for Mum". Things other people did, plans, and help you were given are left out. It is separate from Learned, Food and Culture. All are suggestions to keep, correct or remove, and **Add one** takes what it missed.

**Workplaces and roles** lists each workplace with your role and dates. They come from a profile or CV, from writing such as "started working at", or from **Add a workplace**. What you did there is listed under it and moves with it. "At work" in the diary means the only job you had at that date. A workplace does not count as a visit. If the place lists do not have a workplace it is put in the middle of its town, and says so, until you move it.

**Work comes only from your diary and the files you add yourself.** Nothing about your work is looked up online or taken from an account. To see only what your diary pages say, open **Workplaces and roles** and untick **Show work from other files I add, not only diary pages**.

## LinkedIn, a CV and other web pages

LinkedIn does not allow programs to read a profile from its link, so the map never opens it. Save your own profile and add the file:

- **PDF**: on a computer, open your profile, then **Resources** (or **More**) and **Save to PDF**. This has the most in it.
- **Screenshots** of the Experience, Volunteering, Education and Skills sections. Several that overlap are fine. The dates must be in the picture, because they are how a job is recognised.
- **Copied text**, pasted under **Add by hand**.
- **LinkedIn's download of your data**, unzipped: `Positions.csv`, `Education.csv`, `Volunteering.csv`, `Skills.csv`. Lists of your connections and messages are refused, because they are about other people.

Any other web page can be added as a saved page (Ctrl+S, `.html` or `.mhtml`), a PDF or a screenshot. Its places are marked as only mentioned until you say you went. Printed words in screenshots are read by the text reader on this PC or the Pi, or in your own browser on the website. No picture is sent to an online service. Small or blurry text may be misread, so check names and dates.

## What it reads

| What | Types | How it is placed |
|---|---|---|
| Handwriting and scans | jpg, jfif, png, tif, bmp, gif, webp, heic, pdf | By the dates and places in the writing. The picture's own date and GPS are ignored, because they say when and where the page was photographed. |
| Photos | the same picture types | By the GPS position and date the camera stored |
| Documents | txt, md, log, docx, docm, doc, rtf, odt, html, pdf | By the dates and places in the text. Pictures inside docx and odt are read too. |
| Slides | pptx, pptm, odp | The same, with their notes and pictures |
| Spreadsheets | xlsx, xlsm, ods, csv, tsv | Each row is read as a line of writing on its date. A table with positions is read as rides or places instead. |
| Emails | eml | By the date it was sent. Places in it count as only mentioned until you say you went. |
| Rides | gpx, tcx, or a table with `date`, `name`, `lat`, `lon` | By their position and date |
| Trailforks check-ins | the Check-in History table, copied and pasted, or a full-size screenshot of it | By trail name. See below. |
| Extra place names and trails | a table with `name`, `lat`, `lon`, or geojson, kml, kmz | Used to look up places |

- Handwriting: the program cannot read most of it. Those pages wait under **Check pages** until you type them in or Claude does.
- On the PC, doc needs Microsoft Word, and heic needs the HEIF add-on for Windows. The Pi and the website do not read doc.
- Each diary entry should start with its date. Dates are read day first.
- If a file has no date in its text, a date in its name is used, such as `2015-03-14 letter.pdf`. A name made by a camera, such as `20261225_090350.jpg`, is not used to date writing.
- Not supported: video, sound, zip files, Outlook msg files, old xls and ppt files (save them as xlsx or pptx), Pages, Numbers and OneNote files, password-protected files.

## Trailforks check-ins

The best way is to select the Check-in History table on the Trailforks page, copy it, and paste it under **Add by hand**, then press **Add as Trailforks check-ins**. A full-size screenshot also works. A shrunken one does not, because the letters are too small to read.

The table has no positions. The program looks each trail up in a list of about 11,000 New Zealand trail names from OpenStreetMap, then looks for a place inside the trail's name. After that, a trail with no match goes beside the others ticked off that day, if those are close together. All of these are marked approximate. Other trails are listed under **Trails to place**, where you can also give one area for all of them. Place a trail once and every check-in on it moves there.

## Trails you know but haven't done

A photo of a trail map or brochure is read in all four directions. Trails named on it are shown with a dashed ring, apart from your check-ins. Click one to say **I've done it** or to remove it. A trail you have checked in on is not shown this way. Curved and small map labels are often missed.

`places/my-trails.csv` holds the trails looked up for you, and `places/my-places.csv` the places and companies from your diary. Add a line to `my-places.csv` and restart the map, and the program will find that name on every page. Use the type `Your place`, `Your spot` (only counts when you were within 60 km of it), `Your place unsure` (always asks you to check) or `Company` (named in the diary, not visited).

## Place names

`places` holds about 49,000 New Zealand names from LINZ and 127,000 Australian names from GeoNames, both CC BY 4.0. New Zealand trails are from OpenStreetMap, ODbL. `spots-nz.csv` adds streets, shops, cafes, parks and other spots, also from OpenStreetMap. A street or shop only counts when it is close to somewhere else you were around then, because the same names turn up all over the country. They are loaded the first time the program starts. New Zealand is treated as home: a small place in Australia is only trusted if something else that day is near it.

## How it decides

- **Blue:** a place you went on your own. **Red:** an event with other people, such as a meetup or Techwalk. **Grey:** only mentioned, such as a company. Click a marker to change which it is.
- **Pale with a ring, needs checking:** several places could fit, it may be a person's name, or it is far from that day's photos and check-ins.
- **Dashed line under a name in the text:** several places have the name, and one is clearly the closest to where you were or the largest.
- **Purple:** a check-in. If the writing names no place, the day's check-in or photo is used.

- **Might be places, not on the map:** each entry lists names that look like places but are not in any list. Press **Place it** and click the map, and it is found on your other pages too. Press **Not a place** for the rest.

**Corrections carry over.** What a `Means:` line says on one page is used on other pages near the same place, and `places/learned.csv` holds the ones learned so far: words, the place they mean, where that must be near, and a word the page must also have. Places found this way, and "the hut" after a hut named shortly before, always need checking. Each kind of correction has its own check in `test_diarymap.py` under `Corrections`, in other words and places than the ones corrected.

Your corrections are kept when more files are read. If a file changes after you have corrected its text, your version stays.

## Privacy

All reading is done by software on this PC or on the Pi. The text is kept in `diary.db`, and page pictures in `previews`, both in this folder. The browser downloads map pictures from OpenStreetMap, which can see which area is being viewed, and the map software from unpkg.com. Neither gets diary text or your pictures. The page is also set so the browser refuses to send anything anywhere else.

- **What OpenStreetMap can tell**: your internet address and the area on screen. Zooming right in on your home shows it that neighbourhood, but not that it is your home.
- **On the PC** the map only opens on the PC itself. **On the Pi** anyone on the home network with the password can open it. The plain http address on your home network is not encrypted, so never open port 8080 on your router. Use `Put on the web.bat` instead.
- **People**: first names in `names.txt`, and names after words such as "met" or "with", are never shown as places, food, culture, homes or things learned. Add unusual names to that list. Names stay in the page text, which only you see. A friend who shares a name with a town can still slip through; click it and choose **Not a place**.
- **Sharing a video**: **Hide my home address** is on by default. It calls home "Home" and draws it up to about a kilometre away.
- `diary.db` is not encrypted. Anyone who can sign in as you, or as an administrator, can read it.
- Reading by the program stays on the computer. A page given to Claude to read or type up goes to Claude online.

## As a website

For a website that needs neither the PC nor the Pi to be on, see `README.md` in the `website` folder next to this one. What follows is the other way, with the diary on the Pi.

`Put on the web.bat`, next to this folder, gives the map on the Pi a secure https address through Tailscale, which is free for personal use. The diary stays on the Pi, so the Pi must be on. It asks who can reach it: only your own devices, any browser, or nobody (off). Tailscale passes the traffic along without being able to read it. The address, though not the diary, appears in a public list of web certificates.

You sign in with the map password, and stay signed in for 30 days on that device or until the Pi restarts. After 10 wrong passwords, nobody new can sign in for 15 minutes.

## Erasing pages

Take a file out of `Diary files` and the map asks whether to erase everything that came from it. Or open the document on the map and press **Erase**, which also deletes the file from the folder. A file in a folder you added with **Add a folder** is never deleted, and is not read again unless you add that folder again. Its writing, places, dates, visits, food, culture, things learned, homes, flights, check-ins and page pictures all go. Anything another file also says stays. Moving or renaming a file inside the folder changes nothing.

Erasing does not reach: things you added by hand with **Add one** or **Add a home**, backups, the separate map on the Pi (and its `diary-map.old` copies), the Recycle Bin, or pages given to Claude.

## Pages Claude has typed

`typed` holds the writing of each photographed diary page, one text file with the same name as its photo. When the photo is read, that writing goes into its page by itself and waits under **Check pages**. A page you have corrected and saved is never overwritten. Erasing a page erases its text file too.

Six kinds of line have a meaning on any page, and do not show in the writing:

- `Week of 17/2/20` or `24/2/20 - 1/3/20` starts a week.
- `Only mentioned: Foxton, Sydney` keeps those names on the map as named, not visited.
- `Not places: Bob, York` keeps those names off the map.
- `Been: Example Park` counts a visit where the wording alone looks like a plan.
- `Means: the hut = Example Hut; KFC = KFC, Springfield` says which place some words on the page are about. The words must be spelled as they are on the page.
- `Helped: washed up the dishes = Washed the dishes @ Example Hut` says what you did for others: the words on the page, a short name, and the place or workplace. Separate several with `;`. `Helped: none` finds nothing on that page.
- `Learned: setting up networks = Setting up a wifi network @ Example School` says what you learned, in the same way. It takes the place of what the program finds by its phrases on that page. In both, `@ Home` is where you lived then (`@ Mum's` or `@ Dad's` for one of two homes), and `@ ?` is for when the page does not say where.
- `Role: Secretary at Example Club | volunteer | 2020-03 | | Example Hall` adds a role: what and where, then work, volunteer or study, start, end and place.
- `Way back: 2015-02-01 = Sydney > fly Auckland > fly Wellington` gives the end of a trip that the pages leave out. Leave out
  the date and `=` when you do not know the day.
- `Home: Flat = Example Road, Springfield from 2015-01-01 until 2016-01-31` gives a home and its dates; end it with
  `guess` when you are not sure. With homes named Mum's and Dad's, "went to mums" in the writing decides which one you go back to.
- `Order: 2020-07-14 = Horopito > Old Coach Road > Horopito > Ohakune` gives the order of one day, for when the wording does not show it. A place can be named twice. End the line with `only` to leave the day's other places out.

Without an `Order` line, the order comes from the wording: "via", "after", "that morning", "and back", a drive's end named before its stops, and a place inside another.

## Adding many pages at once

Choose them all under **Add files**, or copy them into the folder. About 100 pages took two and a half minutes on the PC. Progress is shown, one bad file does not stop the rest, and a summary lists what could not be read. **Type in the unread ones** opens them one after another. For pages photographed in order, **These follow each other, in this order** carries the dates from page to page.

## Raspberry Pi

Close the map on the PC and double-click `Move to Pi.bat`, next to this folder. It copies the program and your map to the Pi and sets it up behind a password you choose. It also adds the programs the Pi needs to read pictures and PDFs (Tesseract, Poppler and Pillow, all free) and checks that they work.

After that, use the map on the Pi: open it in a browser and press **Add files**. The Pi reads printed text, not most handwriting, which you type in under **Check pages**. The same version runs on both. With 500 made-up pages on the PC it used under 80 MB of memory, not counting the reading of pictures. In the Pi's own browser the animation uses a lighter drawing, which you can switch with **Lighter, for a slow computer**. The PC and the Pi keep separate maps. If you run `Move to Pi.bat` again, for a newer version, it asks whether to keep the Pi's map, and keeps the old copy in a `diary-map.old` folder either way.

## Dates, camps and earlier years

- A whole date inside the writing (`On Friday 6/2/15 ...`, `- 7/2/15 (wet)`) sets the day for what follows it. A heading for a weekend starts on its first day.
- A camp, or a place you woke up in or packed up from, is where you slept, even when home is near.
- Takeaways go to the town, or where you wrote that you ate them, and not to a trail.
- Something from `my 2015 ...` or `in 2015` is shown under that year.
