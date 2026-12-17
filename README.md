# RAKTSETU – working model (Flask + SQLite)
```
pip install -r requirements.txt
python app.py        # creates raktsetu.db from schema.sql + demo seed, serves http://127.0.0.1:5000
```
Demo logins (password `demo1234`): admin@demo.in, hospital@demo.in, bank@demo.in, donor@demo.in (also bank2@, donor2@, donor3@, hospital2@ unverified).
Journey: hospital creates a request -> verified banks and matching opted-in donors are notified in-app -> configured MSG91 sends SMS to nearby matching donors -> they respond -> hospital accepts (contact revealed) -> bank stock is consumed.
The home page includes an OpenStreetMap/Leaflet map of verified hospitals and blood banks, a nearby list and directions links. Anyone can submit a public emergency alert; hospital requests and public alerts use the existing urgency radii to match donors by blood group and location. Public alerts are limited to one per source IP per 15 minutes. A callback number is shared by SMS only when the requester gives explicit consent.

To enable SMS, set `MSG91_AUTH_KEY` and `MSG91_TEMPLATE_ID` in the server environment and configure an approved MSG91 Flow template with placeholders `VAR1` blood group, `VAR2` units, `VAR3` urgency, `VAR4` radius in km, `VAR5` map link, and `VAR6` next step. SMS goes only to donors who opted in, are marked available, meet the donation cooldown, and have a valid Indian mobile number. Up to 100 distinct phone numbers are included per alert. Without MSG91 configuration, in-app notifications still work and the UI reports that SMS was not configured. “Submitted” means MSG91 accepted the API request, not that the carrier delivered it.

Files: `app.py` (routes, matching, auth, seed, MSG91 integration), `schema.sql` (tables, FKs, indexes, checks), `templates/` (HTML).
Included: password hashing, sessions, role guards, CSRF tokens, parameterised SQL, audit log, consent-based contact sharing.
Production: Set a strong `SECRET_KEY`; add CAPTCHA and stronger abuse controls for public alerts; use PostgreSQL + HTTPS in production. Map tiles require an internet connection.
