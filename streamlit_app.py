import os
import re
import uuid
import hashlib
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, date, timezone
import psycopg2
import psycopg2.extras
import streamlit as st
from streamlit_cookies_controller import CookieController

st.set_page_config(page_title="HatchWise AI", page_icon="✅", layout="wide")

DB_NAME = "todo_app.db"
SESSION_DAYS = 7

DEMO_USERNAME = "judge_demo"
DEMO_EMAIL = "judge@hatchwise.ai"
DEMO_PASSWORD = "Demo1234!"

PRIORITY_BADGES = {
    "High": "🔴 High",
    "Medium": "🟡 Medium",
    "Low": "🟢 Low",
}

cookies = CookieController()


# --- DATABASE SETUP (SUPABASE POSTGRESQL + SQLITE FALLBACK) ---
def get_database_url():
    try:
        if "DATABASE_URL" in st.secrets:
            return st.secrets["DATABASE_URL"]
    except Exception:
        pass
    return os.getenv("DATABASE_URL")


DATABASE_URL = get_database_url()
IS_POSTGRES = bool(DATABASE_URL and DATABASE_URL.startswith(("postgres://", "postgresql://")))


def adapt_query(sql: str) -> str:
    return sql.replace("?", "%s") if IS_POSTGRES else sql


@contextmanager
def get_conn():
    if IS_POSTGRES:
        conn = psycopg2.connect(
            DATABASE_URL,
            sslmode="require",
            cursor_factory=psycopg2.extras.RealDictCursor,
        )
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(DB_NAME, timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def run_query(conn, sql: str, params: tuple = ()):
    cur = conn.cursor()
    cur.execute(adapt_query(sql), params)
    return cur


# --- AUTH & VALIDATION HELPERS ---
def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def is_valid_email(email: str) -> bool:
    return bool(re.match(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", email))


def is_valid_username(username: str) -> bool:
    return bool(re.match(r"^[a-zA-Z0-9_.-]{3,30}$", username))


def create_session(user_id: int) -> str:
    token = str(uuid.uuid4())
    expires_at = (datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)).isoformat()
    with get_conn() as conn:
        run_query(
            conn,
            "INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)",
            (token, user_id, expires_at),
        )
    cookies.set("session_token", token, max_age=SESSION_DAYS * 86400)
    return token


def get_current_user():
    if "user" in st.session_state and st.session_state.user:
        return st.session_state.user

    token = cookies.get("session_token")
    if not token:
        return None

    with get_conn() as conn:
        row = run_query(
            conn,
            """
            SELECT u.id, u.username, u.email, s.expires_at
            FROM sessions s
            JOIN users u ON s.user_id = u.id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()

        if not row:
            return None

        exp = datetime.fromisoformat(row["expires_at"])
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)

        if exp < datetime.now(timezone.utc):
            run_query(conn, "DELETE FROM sessions WHERE token = ?", (token,))
            cookies.remove("session_token")
            return None

        user = {
            "id": row["id"],
            "username": row["username"],
            "email": row["email"] or "",
        }
        st.session_state.user = user
        return user


def logout():
    token = cookies.get("session_token")
    if token:
        with get_conn() as conn:
            run_query(conn, "DELETE FROM sessions WHERE token = ?", (token,))
        cookies.remove("session_token")
    st.session_state.clear()
    st.rerun()


# --- INITIALIZE DATABASE & SEED DEMO ACCOUNT ---
@st.cache_resource
def init_db():
    with get_conn() as conn:
        if IS_POSTGRES:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id SERIAL PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    email TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    expires_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS lists (
                    id SERIAL PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    name TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS items (
                    id SERIAL PRIMARY KEY,
                    list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
                    text TEXT NOT NULL,
                    completed INTEGER DEFAULT 0,
                    priority TEXT DEFAULT 'Medium',
                    due_date TEXT
                );
            """)
        else:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    email TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    expires_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS lists (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    list_id INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    completed INTEGER DEFAULT 0,
                    priority TEXT DEFAULT 'Medium',
                    due_date TEXT,
                    FOREIGN KEY (list_id) REFERENCES lists(id) ON DELETE CASCADE
                );
            """)


def seed_demo_account():
    demo_password_hash = hash_password(DEMO_PASSWORD)

    with get_conn() as conn:
        existing = run_query(
            conn,
            "SELECT id FROM users WHERE LOWER(email) = ?",
            (DEMO_EMAIL,),
        ).fetchone()

        if existing:
            return

        if IS_POSTGRES:
            row = run_query(
                conn,
                "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?) RETURNING id",
                (DEMO_USERNAME, DEMO_EMAIL, demo_password_hash),
            ).fetchone()
            user_id = row["id"]
        else:
            cur = run_query(
                conn,
                "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                (DEMO_USERNAME, DEMO_EMAIL, demo_password_hash),
            )
            user_id = cur.lastrowid

        today = date.today()
        yesterday_str = (today - timedelta(days=1)).isoformat()
        today_str = today.isoformat()
        next_week_str = (today + timedelta(days=5)).isoformat()

        # List 1: Sabon Gari Hatchery
        if IS_POSTGRES:
            l1 = run_query(
                conn,
                "INSERT INTO lists (user_id, name) VALUES (?, ?) RETURNING id",
                (user_id, "Sabon Gari Hatchery"),
            ).fetchone()["id"]
        else:
            l1 = run_query(
                conn,
                "INSERT INTO lists (user_id, name) VALUES (?, ?)",
                (user_id, "Sabon Gari Hatchery"),
            ).lastrowid

        list1_items = [
            ("Check backup generator fuel & inverter switchover time", 0, "High", yesterday_str),
            ("Candle Batch #14 eggs (Day 18 transfer to hatcher)", 0, "High", today_str),
            ("Log ambient storage room humidity & temperature", 0, "Medium", next_week_str),
            ("Calibrate digital hygrometer against wet-bulb thermometer", 1, "High", yesterday_str),
            ("Disinfect setter trays before loading new breeder batch", 1, "Low", None),
        ]
        for text, completed, priority, due_date in list1_items:
            run_query(
                conn,
                "INSERT INTO items (list_id, text, completed, priority, due_date) VALUES (?, ?, ?, ?, ?)",
                (l1, text, completed, priority, due_date),
            )

        # List 2: Sabon Gari Hatchery - Flock & Feed
        if IS_POSTGRES:
            l2 = run_query(
                conn,
                "INSERT INTO lists (user_id, name) VALUES (?, ?) RETURNING id",
                (user_id, "Sabon Gari Hatchery - Flock & Feed"),
            ).fetchone()["id"]
        else:
            l2 = run_query(
                conn,
                "INSERT INTO lists (user_id, name) VALUES (?, ?)",
                (user_id, "Sabon Gari Hatchery - Flock & Feed"),
            ).lastrowid

        list2_items = [
            ("Add Vitamin E + Selenium premix to breeder mash", 0, "High", today_str),
            ("Verify 1:10 rooster-to-hen ratio in Pen B", 0, "Medium", None),
            ("Inspect borehole water filter & drinker lines", 1, "Medium", yesterday_str),
        ]
        for text, completed, priority, due_date in list2_items:
            run_query(
                conn,
                "INSERT INTO items (list_id, text, completed, priority, due_date) VALUES (?, ?, ?, ?, ?)",
                (l2, text, completed, priority, due_date),
            )

init_db()
seed_demo_account()
# --- AUTH & VALIDATION HELPERS ---
def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()

def is_valid_email(email: str) -> bool:
    return bool(re.match(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", email))


def is_valid_username(username: str) -> bool:
    return bool(re.match(r"^[a-zA-Z0-9_.-]{3,30}$", username))


def create_session(user_id: int) -> str:
    token = str(uuid.uuid4())
    expires_at = (datetime.utcnow() + timedelta(days=SESSION_DAYS)).isoformat()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)",
            (token, user_id, expires_at),
        )
    cookies.set("session_token", token, max_age=SESSION_DAYS * 86400)
    return token


def get_current_user():
    if "user" in st.session_state and st.session_state.user:
        return st.session_state.user

    token = cookies.get("session_token")
    if not token:
        return None

    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.username, u.email, s.expires_at
            FROM sessions s
            JOIN users u ON s.user_id = u.id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()

        if not row:
            return None

        if datetime.fromisoformat(row["expires_at"]) < datetime.utcnow():
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            cookies.remove("session_token")
            return None

        user = {
            "id": row["id"],
            "username": row["username"],
            "email": row["email"] or "",
        }
        st.session_state.user = user
        return user


def logout():
    token = cookies.get("session_token")
    if token:
        with get_conn() as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
        cookies.remove("session_token")
    st.session_state.clear()
    st.rerun()
# --- UI: AUTHENTICATION PAGE ---
def render_auth():
    st.title("✅ HatchWise AI")
    tab_login, tab_signup = st.tabs(["Log In", "Sign Up"])

    with tab_login:
        with st.form("login_form"):
            identifier = st.text_input("Email or Username").strip().lower()
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Log In", use_container_width=True)

            if submitted:
                if not identifier or not password:
                    st.error("Please fill in both your email/username and password.")
                else:
                    with get_conn() as conn:
                        user = conn.execute(
                            """
                            SELECT id, username, email, password_hash
                            FROM users
                            WHERE LOWER(username) = ? OR LOWER(email) = ?
                            """,
                            (identifier, identifier),
                        ).fetchone()

                    if not user or user["password_hash"] != hash_password(password):
                        st.error("Invalid email/username or password.")
                    else:
                        create_session(user["id"])
                        st.session_state.user = {
                            "id": user["id"],
                            "username": user["username"],
                            "email": user["email"] or "",
                        }
                        st.rerun()

    with tab_signup:
        with st.form("signup_form"):
            new_username = st.text_input("Username", placeholder="e.g., alex_dev").strip()
            new_email = st.text_input("Email Address", placeholder="you@example.com").strip().lower()
            new_pass = st.text_input("Password", type="password")
            confirm_pass = st.text_input("Confirm Password", type="password")
            submitted = st.form_submit_button("Create Account", use_container_width=True)

            if submitted:
                if not new_username or not new_email or not new_pass or not confirm_pass:
                    st.error("All fields are required.")
                elif not is_valid_username(new_username):
                    st.error("Username must be 3–30 characters using letters, numbers, dots, hyphens, or underscores.")
                elif not is_valid_email(new_email):
                    st.error("Please enter a valid email address (e.g., name@example.com).")
                elif len(new_pass) < 6:
                    st.error("Password must be at least 6 characters long.")
                elif new_pass != confirm_pass:
                    st.error("Passwords do not match.")
                else:
                    user_id = None
                    with get_conn() as conn:
                        existing_user = conn.execute(
                            "SELECT id FROM users WHERE LOWER(username) = ?",
                            (new_username.lower(),),
                        ).fetchone()
                        existing_email = conn.execute(
                            "SELECT id FROM users WHERE LOWER(email) = ?",
                            (new_email,),
                        ).fetchone()

                        if existing_user:
                            st.error(f"The username '{new_username}' is already taken.")
                        elif existing_email:
                            st.error(f"An account with '{new_email}' already exists. Please log in.")
                        else:
                            cur = conn.execute(
                                "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                                (new_username, new_email, hash_password(new_pass)),
                            )
                            user_id = cur.lastrowid

                    if user_id:
                        create_session(user_id)
                        st.session_state.user = {
                            "id": user_id,
                            "username": new_username,
                            "email": new_email,
                        }
                        st.rerun()
# --- UI: DELETE CONFIRMATION DIALOG ---
@st.dialog("Confirm List Deletion")
def confirm_delete_dialog(list_id: int, list_name: str):
    st.warning(f"Are you sure you want to delete **{list_name}** and all its items? This cannot be undone.")
    col1, col2 = st.columns(2)
    with col1:
        if st.button("Yes, Delete", type="primary", use_container_width=True):
            with get_conn() as conn:
                conn.execute("DELETE FROM lists WHERE id = ?", (list_id,))
            st.rerun()
    with col2:
        if st.button("Cancel", use_container_width=True):
            st.rerun()
# --- UI: EDIT PROFILE DIALOG ---
@st.dialog("Account & Profile Settings")
def edit_profile_dialog(user: dict):
    tab_profile, tab_password, tab_danger = st.tabs(
        ["Profile Info", "Change Password", "Delete Account"]
    )

    with tab_profile:
        with st.form("edit_profile_form"):
            updated_username = st.text_input("Username", value=user["username"]).strip()
            updated_email = st.text_input(
                "Email Address", value=user.get("email", "")
            ).strip().lower()

            col1, col2 = st.columns(2)
            with col1:
                save_clicked = st.form_submit_button(
                    "Save Changes", type="primary", use_container_width=True
                )
            with col2:
                cancel_clicked = st.form_submit_button("Cancel", use_container_width=True)

            if cancel_clicked:
                st.rerun()

            if save_clicked:
                if not updated_username or not updated_email:
                    st.error("Both username and email are required.")
                elif not is_valid_username(updated_username):
                    st.error(
                        "Username must be 3–30 characters using letters, numbers, dots, hyphens, or underscores."
                    )
                elif not is_valid_email(updated_email):
                    st.error("Please enter a valid email address (e.g., name@example.com).")
                else:
                    with get_conn() as conn:
                        dup_user = conn.execute(
                            "SELECT id FROM users WHERE LOWER(username) = ? AND id != ?",
                            (updated_username.lower(), user["id"]),
                        ).fetchone()
                        dup_email = conn.execute(
                            "SELECT id FROM users WHERE LOWER(email) = ? AND id != ?",
                            (updated_email, user["id"]),
                        ).fetchone()

                        if dup_user:
                            st.error(f"The username '{updated_username}' is already taken.")
                        elif dup_email:
                            st.error(
                                f"The email '{updated_email}' is already linked to another account."
                            )
                        else:
                            conn.execute(
                                "UPDATE users SET username = ?, email = ? WHERE id = ?",
                                (updated_username, updated_email, user["id"]),
                            )
                            st.session_state.user["username"] = updated_username
                            st.session_state.user["email"] = updated_email
                            st.rerun()

    with tab_password:
        with st.form("change_password_form"):
            current_pw = st.text_input("Current Password", type="password")
            new_pw = st.text_input("New Password", type="password")
            confirm_pw = st.text_input("Confirm New Password", type="password")

            pw_col1, pw_col2 = st.columns(2)
            with pw_col1:
                update_pw_clicked = st.form_submit_button(
                    "Update Password", type="primary", use_container_width=True
                )
            with pw_col2:
                cancel_pw_clicked = st.form_submit_button("Cancel", use_container_width=True)

            if cancel_pw_clicked:
                st.rerun()

            if update_pw_clicked:
                if not current_pw or not new_pw or not confirm_pw:
                    st.error("All password fields are required.")
                elif len(new_pw) < 6:
                    st.error("New password must be at least 6 characters long.")
                elif new_pw != confirm_pw:
                    st.error("New passwords do not match.")
                elif current_pw == new_pw:
                    st.error("New password must be different from your current password.")
                else:
                    with get_conn() as conn:
                        row = conn.execute(
                            "SELECT password_hash FROM users WHERE id = ?",
                            (user["id"],),
                        ).fetchone()

                        if not row or row["password_hash"] != hash_password(current_pw):
                            st.error("Current password is incorrect.")
                        else:
                            conn.execute(
                                "UPDATE users SET password_hash = ? WHERE id = ?",
                                (hash_password(new_pw), user["id"]),
                            )
                            st.success("Password updated successfully!")

    with tab_danger:
        st.error(
            "⚠️ **Permanent Action**: Deleting your account will permanently erase your profile, "
            "all of your to-do lists, and all tasks. This cannot be undone."
        )
        with st.form("delete_account_form"):
            confirm_pw_del = st.text_input(
                "Enter your password to confirm account deletion", type="password"
            )
            confirm_check = st.checkbox(
                "I understand that my account and all lists will be permanently deleted."
            )

            del_col1, del_col2 = st.columns(2)
            with del_col1:
                delete_clicked = st.form_submit_button(
                    "Permanently Delete Account", type="primary", use_container_width=True
                )
            with del_col2:
                cancel_del_clicked = st.form_submit_button("Cancel", use_container_width=True)

            if cancel_del_clicked:
                st.rerun()

            if delete_clicked:
                if not confirm_pw_del:
                    st.error("Please enter your password to confirm.")
                elif not confirm_check:
                    st.error("Please check the confirmation box first.")
                else:
                    with get_conn() as conn:
                        row = conn.execute(
                            "SELECT password_hash FROM users WHERE id = ?",
                            (user["id"],),
                        ).fetchone()

                        if not row or row["password_hash"] != hash_password(confirm_pw_del):
                            st.error("Incorrect password. Account was not deleted.")
                        else:
                            conn.execute("DELETE FROM users WHERE id = ?", (user["id"],))
                            if cookies.get("session_token"):
                                cookies.remove("session_token")
                            st.session_state.clear()
                            st.rerun()
# --- UI: DASHBOARD ---
def render_dashboard(user: dict):
    with st.sidebar:
        st.subheader(f"👤 {user['username']}")
        if user.get("email"):
            st.caption(f"✉️ {user['email']}")

        prof_col1, prof_col2 = st.columns(2)
        with prof_col1:
            if st.button("Edit Profile", use_container_width=True):
                edit_profile_dialog(user)
        with prof_col2:
            if st.button("Log Out", use_container_width=True):
                logout()
        st.divider()

        st.markdown("### ➕ New List")
        with st.form("new_list_form", clear_on_submit=True):
            list_name = st.text_input("List Name", placeholder="e.g., Groceries, Work").strip()
            if st.form_submit_button("Create List", use_container_width=True):
                if not list_name:
                    st.error("List name cannot be empty.")
                else:
                    with get_conn() as conn:
                        conn.execute(
                            "INSERT INTO lists (user_id, name) VALUES (?, ?)",
                            (user["id"], list_name),
                        )
                    st.rerun()

    st.title("📋 My Lists Dashboard")

    f_col1, f_col2, f_col3 = st.columns(3)
    with f_col1:
        priority_filter = st.multiselect(
            "Filter by Priority",
            options=["High", "Medium", "Low"],
            default=["High", "Medium", "Low"],
        )
    with f_col2:
        due_filter = st.selectbox(
            "Filter by Due Date",
            options=["All Tasks", "Overdue", "Due Today", "Upcoming", "No Due Date"],
        )
    with f_col3:
        status_filter = st.selectbox(
            "Filter by Status",
            options=["All", "Open Only", "Completed Only"],
        )

    with get_conn() as conn:
        lists = conn.execute(
            """
            SELECT l.id, l.name,
                   COUNT(CASE WHEN i.completed = 0 THEN 1 END) AS open_count,
                   COUNT(i.id) AS total_count
            FROM lists l
            LEFT JOIN items i ON l.id = i.list_id
            WHERE l.user_id = ?
            GROUP BY l.id
            ORDER BY l.id DESC
            """,
            (user["id"],),
        ).fetchall()

    if not lists:
        st.info("You don't have any lists yet. Create one in the sidebar to get started!")
        return

    today_str = date.today().isoformat()
    cols = st.columns(2)
    for idx, lst in enumerate(lists):
        with cols[idx % 2]:
            render_list_card(lst, priority_filter, due_filter, status_filter, today_str)


# --- HELPER: SINGLE LIST CARD ---
def render_list_card(lst, priority_filter, due_filter, status_filter, today_str: str):
    list_id = lst["id"]
    with st.container(border=True):
        top_col1, top_col2, top_col3 = st.columns([6, 1, 1])
        with top_col1:
            st.subheader(lst["name"])
            st.caption(f"**{lst['open_count']}** open of {lst['total_count']} total items")
        with top_col2:
            if st.button("✏️", key=f"rename_btn_{list_id}", help="Rename list"):
                st.session_state[f"renaming_{list_id}"] = not st.session_state.get(
                    f"renaming_{list_id}", False
                )
        with top_col3:
            if st.button("🗑️", key=f"del_btn_{list_id}", help="Delete list"):
                confirm_delete_dialog(list_id, lst["name"])

        if st.session_state.get(f"renaming_{list_id}", False):
            with st.form(f"rename_form_{list_id}"):
                new_name = st.text_input("New list name", value=lst["name"]).strip()
                r_col1, r_col2 = st.columns(2)
                with r_col1:
                    if st.form_submit_button("Save Name", use_container_width=True):
                        if new_name:
                            with get_conn() as conn:
                                conn.execute(
                                    "UPDATE lists SET name = ? WHERE id = ?",
                                    (new_name, list_id),
                                )
                            st.session_state[f"renaming_{list_id}"] = False
                            st.rerun()
                        else:
                            st.error("Name cannot be empty.")
                with r_col2:
                    if st.form_submit_button("Cancel", use_container_width=True):
                        st.session_state[f"renaming_{list_id}"] = False
                        st.rerun()

        st.divider()

        with st.form(f"add_item_form_{list_id}", clear_on_submit=True):
            item_text = st.text_input(
                "New item",
                placeholder="Add a task...",
                label_visibility="collapsed",
            ).strip()
            meta_c1, meta_c2, meta_c3 = st.columns([2, 2, 1])
            with meta_c1:
                item_priority = st.selectbox(
                    "Priority",
                    options=["High", "Medium", "Low"],
                    index=1,
                    label_visibility="collapsed",
                )
            with meta_c2:
                item_due = st.date_input(
                    "Due Date",
                    value=None,
                    format="YYYY-MM-DD",
                    label_visibility="collapsed",
                )
            with meta_c3:
                if st.form_submit_button("Add", use_container_width=True):
                    if item_text:
                        due_val = item_due.isoformat() if item_due else None
                        with get_conn() as conn:
                            conn.execute(
                                """
                                INSERT INTO items (list_id, text, completed, priority, due_date)
                                VALUES (?, ?, 0, ?, ?)
                                """,
                                (list_id, item_text, item_priority, due_val),
                            )
                        st.rerun()

        with get_conn() as conn:
            items = conn.execute(
                """
                SELECT id, text, completed,
                       COALESCE(priority, 'Medium') AS priority,
                       due_date
                FROM items
                WHERE list_id = ?
                ORDER BY
                    completed ASC,
                    CASE COALESCE(priority, 'Medium')
                        WHEN 'High' THEN 1
                        WHEN 'Medium' THEN 2
                        WHEN 'Low' THEN 3
                    END ASC,
                    CASE WHEN due_date IS NULL THEN 1 ELSE 0 END ASC,
                    due_date ASC,
                    id DESC
                """,
                (list_id,),
            ).fetchall()

        filtered_items = []
        for item in items:
            if item["priority"] not in priority_filter:
                continue
            if status_filter == "Open Only" and item["completed"]:
                continue
            if status_filter == "Completed Only" and not item["completed"]:
                continue

            d_val = item["due_date"]
            if due_filter == "Overdue" and (not d_val or d_val >= today_str or item["completed"]):
                continue
            elif due_filter == "Due Today" and d_val != today_str:
                continue
            elif due_filter == "Upcoming" and (not d_val or d_val <= today_str):
                continue
            elif due_filter == "No Due Date" and d_val is not None:
                continue

            filtered_items.append(item)

        if not filtered_items and items:
            st.caption("No tasks in this list match your active filters.")

        for item in filtered_items:
            render_item_row(item, today_str)

# --- HELPER: SINGLE TASK ROW ---
def render_item_row(item, today_str: str):
    item_id = item["id"]
    is_editing = st.session_state.get(f"editing_item_{item_id}", False)

    if is_editing:
        with st.form(f"edit_item_form_{item_id}"):
            edited_text = st.text_input(
                "Edit task",
                value=item["text"],
                label_visibility="collapsed",
            ).strip()
            ed_c1, ed_c2 = st.columns(2)
            with ed_c1:
                edited_priority = st.selectbox(
                    "Priority",
                    options=["High", "Medium", "Low"],
                    index=["High", "Medium", "Low"].index(item["priority"]),
                )
            with ed_c2:
                current_due = date.fromisoformat(item["due_date"]) if item["due_date"] else None
                edited_due = st.date_input(
                    "Due Date",
                    value=current_due,
                    format="YYYY-MM-DD",
                )
            ec1, ec2 = st.columns(2)
            with ec1:
                if st.form_submit_button("Save", use_container_width=True):
                    if edited_text:
                        new_due_val = edited_due.isoformat() if edited_due else None
                        with get_conn() as conn:
                            conn.execute(
                                "UPDATE items SET text = ?, priority = ?, due_date = ? WHERE id = ?",
                                (edited_text, edited_priority, new_due_val, item_id),
                            )
                        st.session_state[f"editing_item_{item_id}"] = False
                        st.rerun()
            with ec2:
                if st.form_submit_button("Cancel", use_container_width=True):
                    st.session_state[f"editing_item_{item_id}"] = False
                    st.rerun()
    else:
        ic1, ic2, ic3 = st.columns([7, 1, 1])
        with ic1:
            label = f"~~{item['text']}~~" if item["completed"] else item["text"]
            checked = st.checkbox(label, value=bool(item["completed"]), key=f"chk_{item_id}")
            if checked != bool(item["completed"]):
                with get_conn() as conn:
                    conn.execute(
                        "UPDATE items SET completed = ? WHERE id = ?",
                        (int(checked), item_id),
                    )
                st.rerun()

            badge = PRIORITY_BADGES.get(item["priority"], "🟡 Medium")
            if item["due_date"]:
                if not item["completed"] and item["due_date"] < today_str:
                    due_label = f" · :red[**Overdue ({item['due_date']})**]"
                elif not item["completed"] and item["due_date"] == today_str:
                    due_label = " · :orange[**Due Today**]"
                else:
                    due_label = f" · 📅 {item['due_date']}"
            else:
                due_label = ""
            st.caption(f"{badge}{due_label}")

        with ic2:
            if st.button("✏️", key=f"edit_item_btn_{item_id}", help="Edit item"):
                st.session_state[f"editing_item_{item_id}"] = True
                st.rerun()
        with ic3:
            if st.button("✕", key=f"del_item_btn_{item_id}", help="Delete item"):
                with get_conn() as conn:
                    conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
                st.rerun()


# --- APP ENTRYPOINT ---
current_user = get_current_user()
if current_user:
    render_dashboard(current_user)
else:
    render_auth()
