# HatchWise-AI
# ATF To-Do App (Python / FastAPI + Supabase + Vercel)

A multi-user To-Do list web application built with **FastAPI**, **Jinja2**, and **SQLAlchemy**, backed by **SQLite** for local development and **Supabase PostgreSQL** on **Vercel** in production.

---

## Tech Stack

- **Backend:** Python 3.11+, FastAPI, Starlette SessionMiddleware
- **Frontend:** Jinja2 HTML Templates + Tailwind CSS (CDN)
- **ORM & Auth:** SQLAlchemy, Passlib (`bcrypt`)
- **Database:** SQLite (local) / Supabase PostgreSQL via Transaction Pooler (production)
- **Hosting:** Vercel Serverless Python Runtime

---

## Project Structure

```text
atf-todo/
├── app/
│   ├── index.py          # FastAPI entrypoint, database models, and routes
│   └── templates/
│       ├── index.html    # Main dashboard (lists & tasks)
│       └── login.html    # Sign in & registration page
├── requirements.txt      # Python dependencies
├── .env                  # Local environment variables (gitignored)
└── README.md
```

> **Note for Vercel:** Keep `app/index.py` and `requirements.txt` at the root of the repository (`Root Directory` = `./`) so Vercel automatically detects and deploys the FastAPI routes without returning `404 NOT_FOUND`.

---

## Local Development Setup

### 1. Clone the repository & create a virtual environment

```bash
git clone https://github.com<YOUR_USERNAME>/<YOUR_REPO>.git
cd <YOUR_REPO>

python -m venv venv
# macOS / Linux:
source venv/bin/activate
# Windows:
venv\Scripts\activate
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure local environment variables

Create a `.env` file in the project root:

```env
# Uses local SQLite by default if omitted
DATABASE_URL=sqlite:///./todo.db
SECRET_KEY=local-dev-secret-key-change-in-prod
```

### 4. Run the development server

```bash
uvicorn app.index:app --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser. Database tables (`users`, `lists`, `items`) are created automatically on startup.

---

## Production Deployment (Supabase + Vercel)

### 1. Get the Supabase Transaction Pooler URL

1. Open your project in the [Supabase Dashboard](https://supabase.com).
2. Click **Connect** (or go to **Project Settings → Database**).
3. Select **URI** and switch the **Method** to **Transaction pooler** (Port `6543`).
4. Copy the connection string and replace `[YOUR-PASSWORD]` with your database password (URL-encode any special characters):

```text
postgresql://postgres.[PROJECT-REF]:[YOUR-PASSWORD]@aws-0-[REGION]about:sanitized
```

### 2. Verify Serverless Engine Configuration (`app/index.py`)

Ensure your SQLAlchemy engine uses `NullPool` and `sslmode="require"` when connecting to PostgreSQL so serverless functions do not exhaust Supabase's connection pool:

```python
if DATABASE_URL.startswith("sqlite"):
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
else:
    engine = create_engine(
        DATABASE_URL,
        poolclass=NullPool,
        connect_args={"sslmode": "require"},
    )
```

### 3. Deploy to Vercel

1. Push your code (`app/` and `requirements.txt`) to the root of your GitHub repository.
2. Import the repository in [Vercel](https://vercel.com) with **Root Directory** set to `./`.
3. Add the following **Environment Variables** in **Project Settings → Environment Variables**:

| Key | Value |
| :--- | :--- |
| `DATABASE_URL` | Your Supabase Transaction Pooler URI (port `6543`) |
| `SECRET_KEY` | Output of `python -c "import secrets; print(secrets.token_hex(32))"` |

4. Click **Deploy** (or **Redeploy** if adding variables after the initial import).

---

## Troubleshooting

- **`404 NOT_FOUND` on Vercel:** Verify that `app/index.py` and `requirements.txt` sit directly at the repository root and that Vercel's **Root Directory** setting is empty (`./`).
- **Database connection timeouts on Vercel:** Confirm `DATABASE_URL` uses port `6543` (`https://supabase.com`) rather than direct port `5432`, and that `NullPool` is enabled in `app/index.py`.
