# Practice Manager — Local Psychotherapy Practice Management

A locally hosted practice management application for a psychotherapist:
patients, recurring weekly appointments, sessions with notes, payments,
a weekly calendar, and personal meetings — with full Persian
(RTL + Jalali dates) and English support.

Everything runs on **your own computer**. No cloud services, no external
databases, no data ever leaves the machine.

---

# 🚀 Installation — Step by Step (Windows)

Follow these steps **in order**. Each step is done only once.

## Step 1 — Install Python

1. Download Python from: **https://www.python.org/downloads/**
   (click the big yellow "Download Python 3.x.x" button)
2. Run the downloaded file.
3. ⚠️ **IMPORTANT — on the first install screen, TICK the box
   "Add python.exe to PATH"** (bottom of the screen), then click
   "Install Now" and wait for it to finish.

## Step 2 — Download the app

1. On this page (GitHub), click the green **"<> Code"** button.
2. Click **"Download ZIP"**.
3. Extract (unzip) the downloaded folder somewhere easy, e.g. your
   **Documents** folder. You will get a folder named
   `practice-manager-main`.

> Prefer Git? Instead: `git clone
> https://github.com/rzkoohi/practice-manager.git`

## Step 3 — Install the two required packages (one time)

1. Open the **Start Menu**, type `cmd`, press Enter (opens a black
   command window).
2. Copy-paste this command and press Enter — it moves you into the
   app folder (adjust the path if you extracted it somewhere else):
   ```
   cd "%USERPROFILE%\Documents\practice-manager-main"
   ```
3. Now install the packages:
   ```
   pip install -r requirements.txt
   ```
4. Wait until it finishes (you should see "Successfully installed …").

## Step 4 — Launch the app

**Double-click `Start Practice Manager.bat`** inside the app folder.

- A black window opens (this is the server — **keep it open** while
  using the app).
- Your web browser opens automatically at: **http://127.0.0.1:8765**
  (If it doesn't open, type that address into your browser manually.)

## Step 5 — Log in

| Username | Password    |
|----------|-------------|
| `admin`  | `abcd/1234` |

🔐 **Change this password immediately:** after logging in, go to
**Settings → Change administrator password**.

---

## Daily use

1. Double-click **`Start Practice Manager.bat`**.
2. Open http://127.0.0.1:8765 in your browser (usually opens by itself).
3. When done, close the black window (or press `Ctrl+C` in it) to stop.

Your data is saved automatically in `data\practice.db` inside the app
folder. **To back up everything, just copy that one file.**

## Troubleshooting

| Problem | Fix |
|---|---|
| "python is not recognized" | Python was installed without PATH. Re-run the Python installer → choose "Modify" → tick "Add python.exe to PATH". |
| "pip is not recognized" | Same fix as above. |
| Browser shows "can't reach this page" | Make sure the black server window is open, then reload http://127.0.0.1:8765 |
| Port 8765 already in use | Close other programs using it, or restart the computer and try again. |
| Forgot the password | Delete `data\practice.db` to reset (⚠️ this erases all patients/sessions) — or ask a technician to reset it in the database. |

## Manual start (alternative to the .bat file)

```
python run.py
```

The server binds to **127.0.0.1 only** — it is not reachable from other
computers on your network or the internet.

---

## Project structure

```
practice-manager/
├── run.py                     # Launcher: starts server + opens browser
├── Start Practice Manager.bat # Double-click launcher (Windows)
├── backend/
│   ├── main.py                # FastAPI app: REST API, auth, CSRF, static files
│   ├── db.py                  # SQLite schema + all data-access logic
│   ├── jalali.py              # Jalali ⇄ Gregorian conversion (display only)
│   └── security.py            # PBKDF2 password hashing, signed session cookies
├── frontend/
│   ├── index.html             # SPA shell
│   ├── app.js                 # All pages, modals, calendar logic
│   ├── i18n.js                # Persian / English translations
│   ├── jalali.js              # Browser-side Jalali conversion (same algorithm)
│   └── style.css              # Calm, warm, minimalist design system
├── tests/
│   └── test_app.py            # 23 tests: API, calendar, payments, Jalali, security
└── data/
    ├── practice.db            # SQLite database (created on first run)
    └── .secret_key            # Cookie-signing key (created on first run)
```

## Database location

`data/practice.db` (relative to the project folder). Back up this single
file to back up everything. Deleting it resets the application.

## Implemented features

- **Authentication** — single admin account, PBKDF2-hashed password
  (240k iterations), signed 7-day session cookie, CSRF double-submit
  protection, localhost-only binding, changeable password.
- **Dashboard** — summary cards (active patients, today's appointments,
  upcoming week, pending payments), responsive patient card grid with
  tags / last session / next visit / price / payment status, today's
  agenda, one-click quick actions.
- **Patients** — add / edit / archive / restore (never hard-deleted),
  search, tag filtering, archived view; weekly appointment day+time,
  duration, per-patient price, payment preference, notes, registration
  date.
- **Custom fields** — for patients *and* sessions independently: short
  text, long text, number, date, dropdown, checkbox, multi-select.
  Create, rename, reorder, hide, remove. Removal defaults to
  "archive" (values preserved); "purge" requires an explicit choice.
  Unsafe type changes are rejected once values exist.
- **Sessions** — independent records linked to a patient; statuses
  scheduled / completed / cancelled / no-show / rescheduled; readable
  notes editor; amount charged is **snapshotted at creation** so later
  price changes never rewrite history; duplicate-appointment warning.
- **Payments** — multiple payments per session; paid / partially paid /
  unpaid computed from payment rows; per-patient outstanding balance,
  totals, and payment history; financials kept separate from notes.
- **Weekly calendar** — 7-day grid, vertical time slots (07:00–21:00),
  current-day highlight, prev/next/today navigation. Three visually
  distinct event types: recurring patient appointments (green),
  individual sessions (blue, dimmed when completed, struck through when
  cancelled), personal events (warm brown). Click an empty slot to
  create; click an event to view/edit. Recurring appointments support
  per-date exceptions (cancel or reschedule a single occurrence).
  Recurring appointments never auto-create sessions.
- **Personal meetings** — title, date, time, duration, category
  (personal meeting, doctor appointment, holiday, administrative, other),
  optional weekly repetition with end date.
- **Settings** — language, default session duration, default payment
  method, tag management (name + color, safe removal), custom field
  management for both entities, password change.
- **Internationalization** — complete Persian and English interfaces;
  Persian switches the whole layout to RTL with Vazirmatn typography,
  Persian digits and Jalali dates (with leap-year correctness);
  English uses LTR and Gregorian dates. Dates are always *stored* as
  Gregorian ISO strings and converted only for display. Language choice
  persists between visits.
- **Security & privacy** — parameterized SQL everywhere (no injection),
  input validation via Pydantic, authorization on every endpoint, safe
  error messages, no patient data in logs, no external services.

## Running the tests

```
python -m unittest discover -s tests -v
```

**Result: 23/23 passing** — covering login/CSRF, password change, patient
CRUD, archive/restore with history preserved, search & tag filtering,
session notes persistence, price snapshotting, partial & full payments,
recurring appointment expansion with cancel/reschedule exceptions,
appointments never creating sessions, duplicate detection, custom field
lifecycle (archive vs purge, unsafe type-change rejection), personal
event weekly repetition, settings, dashboard aggregates, SQLite
persistence across restart, Jalali conversions/leap years/month
boundaries, and password hashing.

## Known limitations

- The frontend is dependency-free vanilla JavaScript rather than
  React + TypeScript, because the build machine had no access to npm
  registries. It is a single-page app with the same behavior and zero
  build step — which also makes it easier to run offline on a
  therapist's laptop. The REST API is unchanged, so a React front end
  could be swapped in later without backend changes.
- Calendar drag-and-drop rescheduling is not implemented (the spec
  marks it optional); rescheduling is done via the appointment menu
  with per-date exceptions, which is more explicit and less error-prone.
- Time slots render from 07:00 to 21:00; events outside that window are
  still stored and listed on the patient profile.
- Single administrator account by design; no multi-user roles.
- The secret key for cookie signing is stored next to the database in
  `data/.secret_key`; keep the `data/` folder private.
- Fonts fall back to system fonts if Vazirmatn/Inter are not installed
  (no internet download is required at runtime).
