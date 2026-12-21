# ✅ HatchWise AI

A multi-user task and list management web application built with **Streamlit** and **SQLite**, featuring 7-day cookie-based session persistence, full account management, task prioritization, due-date tracking, and global dashboard filtering.

---

## What Was Built

* **Authentication & Persistent Sessions (`render_auth`, `create_session`):** Users can sign up and log in using either a username or email address. Sessions remain active across browser refreshes for 7 days via browser cookies (`streamlit-cookies-controller`) validated against a SQLite `sessions` table.
* **Account & Profile Management (`edit_profile_dialog`):** A tabbed modal dialog allowing users to update their username/email, change their password, or permanently delete their account (cascading to delete all associated sessions, lists, and tasks).
* **Multi-List Dashboard (`render_dashboard`, `render_list_card`):** Users can create, rename, and delete to-do lists displayed in a responsive two-column card grid with live `open` vs. `total` task counters and deletion confirmation dialogs.
* **Task Tracking (`render_item_row`):** Add, edit, complete, and delete tasks within any list. Each task supports `High`, `Medium`, and `Low` priority badges (`🔴`, `🟡`, `🟢`) and optional `YYYY-MM-DD` due dates with automatic **Overdue** and **Due Today** status highlights.
* **Automatic Sorting & Global Filters:** Tasks automatically sort by open status first, priority rank (`High` → `Low`), and nearest due date. A dashboard filter bar lets users filter across all lists simultaneously by **Priority**, **Due Date** (`Overdue`, `Due Today`, `Upcoming`, `No Due Date`), and **Status** (`All`, `Open Only`, `Completed Only`).

---

## Tech Stack & Hosting

* **Language:** Python 3.9+
* **Web Framework & UI:** [Streamlit](https://streamlit.io) (`st.dialog`, `st.form`, `st.tabs`, `st.session_state`)
* **Cookie Management:** `streamlit-cookies-controller`
* **Database:** SQLite (`todo_app.db`) configured with Write-Ahead Logging (`PRAGMA journal_mode=WAL`) and foreign-key cascading (`PRAGMA foreign_keys = ON`)
* **Hosting:** Deployed on **Streamlit Community Cloud** directly from the [learnbuild2-star/HatchWise-AI](https://github.com/learnbuild2-star/HatchWise-AI) repository (`main` branch, entrypoint `streamlit_app.py`).

---

## How to Run Locally

### Prerequisites
* Python 3.9 or higher
* `pip`
* Git

### Steps

1. **Clone the repository**
   ```bash
   git clone https://github.com
   cd HatchWise-AI
   ```

2. **Create and activate a virtual environment**
   ```bash
   python -m venv venv
   # Windows:
   venv\Scripts\activate
   # macOS / Linux:
   source venv/bin/activate
   ```

3. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```
   *(If installing manually without `requirements.txt`, run `pip install streamlit streamlit-cookies-controller`)*

4. **Launch the application**
   ```bash
   streamlit run streamlit_app.py
   ```

5. **Access in your browser**
   Open `http://localhost:8501`. The SQLite database (`todo_app.db`) and tables (`users`, `sessions`, `lists`, `items`) initialize automatically on startup.

---

## Known Issues

* **Ephemeral Storage on Streamlit Community Cloud:** Because data is stored in a local `todo_app.db` SQLite file, Streamlit Community Cloud's ephemeral filesystem will reset the database whenever the app container reboots, sleeps from inactivity, or redeploys from GitHub.
* **Unsalted SHA-256 Password Hashing:** `hash_password()` uses plain `hashlib.sha256` without a cryptographic salt. Migrating to `bcrypt` or `argon2-cffi` is recommended for stronger account security.
* **Initial Cookie Read Delay:** `streamlit-cookies-controller` communicates via a frontend browser component, which can occasionally require an extra Streamlit rerun before detecting an existing `session_token` cookie on initial page load.
* **Deprecated UTC Call:** `datetime.utcnow()` is deprecated in Python 3.12+ and will emit deprecation warnings; replacing it with `datetime.now(timezone.utc)` is recommended.
