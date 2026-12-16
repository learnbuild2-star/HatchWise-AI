import os
import secrets
import bcrypt
import streamlit as st
from sqlalchemy import create_engine, Column, Integer, String, Boolean, ForeignKey
from sqlalchemy.orm import sessionmaker, declarative_base, relationship
from sqlalchemy.pool import NullPool
from dotenv import load_dotenv

load_dotenv()

# --- 1. Database Setup ---
def get_database_url() -> str:
    try:
        if "DATABASE_URL" in st.secrets:
            url = st.secrets["DATABASE_URL"]
        else:
            url = os.getenv("DATABASE_URL", "sqlite:///./todo.db")
    except Exception:
        url = os.getenv("DATABASE_URL", "sqlite:///./todo.db")

    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    return url

DATABASE_URL = get_database_url()

@st.cache_resource
def get_engine():
    if DATABASE_URL.startswith("sqlite"):
        return create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
    return create_engine(
        DATABASE_URL,
        poolclass=NullPool,
        connect_args={"sslmode": "require"},
    )

engine = get_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# --- 2. Models ---
class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    session_token = Column(String, unique=True, index=True, nullable=True)
    lists = relationship("TodoList", back_populates="owner", cascade="all, delete-orphan")

class TodoList(Base):
    __tablename__ = "lists"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    owner = relationship("User", back_populates="lists")
    items = relationship("TodoItem", back_populates="todo_list", cascade="all, delete-orphan")

class TodoItem(Base):
    __tablename__ = "items"
    id = Column(Integer, primary_key=True, index=True)
    content = Column(String, nullable=False)
    is_done = Column(Boolean, default=False, nullable=False)
    list_id = Column(Integer, ForeignKey("lists.id"), nullable=False)
    todo_list = relationship("TodoList", back_populates="items")

Base.metadata.create_all(bind=engine)

# --- 3. Security Helpers ---
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))

def create_session(db, user: User) -> str:
    token = secrets.token_urlsafe(32)
    user.session_token = token
    db.commit()
    st.session_state["session_token"] = token
    st.query_params["sid"] = token
    return token

def get_authenticated_user(db):
    token = st.session_state.get("session_token") or st.query_params.get("sid")
    if not token:
        return None
    user = db.query(User).filter(User.session_token == token).first()
    if user:
        st.session_state["session_token"] = token
        if st.query_params.get("sid") != token:
            st.query_params["sid"] = token
    return user

def logout_user(db, user: User):
    if user:
        user.session_token = None
        db.commit()
    st.session_state.clear()
    st.query_params.clear()

# --- 4. Page Setup ---
st.set_page_config(page_title="To-Do Lists", page_icon="✅", layout="wide")

db = SessionLocal()

try:
    current_user = get_authenticated_user(db)

    # ==========================================
    # SIGNED-OUT VIEW: LOGIN & SIGN UP
    # ==========================================
    if not current_user:
        _, center_col, _ = st.columns([1, 1.4, 1])
        with center_col:
            st.title("✅ To-Do App")
            st.caption("Sign in or create an account to manage your lists across any device.")

            tab_login, tab_signup = st.tabs(["Log In", "Sign Up"])

            with tab_login:
                with st.form("login_form"):
                    email = st.text_input("Email or Username").strip().lower()
                    password = st.text_input("Password", type="password")
                    submitted = st.form_submit_button("Log In", type="primary", use_container_width=True)

                    if submitted:
                        if not email or not password:
                            st.error("Please enter both your email/username and password.")
                        else:
                            user = db.query(User).filter(User.email == email).first()
                            if not user or not verify_password(password, user.hashed_password):
                                st.error("Invalid credentials. Check your email/username and password.")
                            else:
                                create_session(db, user)
                                st.rerun()

            with tab_signup:
                with st.form("signup_form"):
                    new_email = st.text_input("Email or Username").strip().lower()
                    new_password = st.text_input("Password (min 6 characters)", type="password")
                    confirm_password = st.text_input("Confirm Password", type="password")
                    created = st.form_submit_button("Create Account", type="primary", use_container_width=True)

                    if created:
                        if not new_email or not new_password or not confirm_password:
                            st.error("All fields are required.")
                        elif len(new_password) < 6:
                            st.error("Password must be at least 6 characters long.")
                        elif new_password != confirm_password:
                            st.error("Passwords do not match.")
                        elif db.query(User).filter(User.email == new_email).first():
                            st.error("An account with that email/username already exists.")
                        else:
                            new_user = User(
                                email=new_email,
                                hashed_password=hash_password(new_password),
                            )
                            db.add(new_user)
                            db.commit()
                            db.refresh(new_user)
                            create_session(db, new_user)
                            st.rerun()

    # ==========================================
    # LOGGED-IN VIEW: LISTS & ITEMS DASHBOARD
    # ==========================================
    else:
        # Sidebar: User Info, Logout & Lists
        with st.sidebar:
            st.markdown(f"👤 **{current_user.email}**")
            if st.button("Log Out", use_container_width=True):
                logout_user(db, current_user)
                st.rerun()

            st.divider()
            st.subheader("My Lists")

            # Create a new list
            with st.form("create_list_form", clear_on_submit=True):
                new_list_name = st.text_input("New list name", placeholder="e.g. Groceries, Work", label_visibility="collapsed")
                if st.form_submit_button("+ Create List", use_container_width=True):
                    clean_name = new_list_name.strip()
                    if not clean_name:
                        st.warning("List name cannot be empty.")
                    else:
                        new_lst = TodoList(name=clean_name, user_id=current_user.id)
                        db.add(new_lst)
                        db.commit()
                        db.refresh(new_lst)
                        st.session_state["selected_list_id"] = new_lst.id
                        st.session_state["confirm_delete_list"] = False
                        st.session_state["renaming_list"] = False
                        st.rerun()

            # Fetch strictly this user's lists
            user_lists = (
                db.query(TodoList)
                .filter(TodoList.user_id == current_user.id)
                .order_by(TodoList.id.asc())
                .all()
            )

            active_list = None
            if user_lists:
                valid_ids = [lst.id for lst in user_lists]
                if st.session_state.get("selected_list_id") not in valid_ids:
                    st.session_state["selected_list_id"] = valid_ids[0]

                def format_list_label(lst_id: int) -> str:
                    lst = next(l for l in user_lists if l.id == lst_id)
                    open_items = sum(1 for item in lst.items if not item.is_done)
                    return f"{lst.name}  ({open_items} open)"

                chosen_id = st.radio(
                    "Select a list",
                    options=valid_ids,
                    index=valid_ids.index(st.session_state["selected_list_id"]),
                    format_func=format_list_label,
                    label_visibility="collapsed",
                )

                if chosen_id != st.session_state["selected_list_id"]:
                    st.session_state["selected_list_id"] = chosen_id
                    st.session_state["confirm_delete_list"] = False
                    st.session_state["renaming_list"] = False
                    st.session_state["editing_item_id"] = None
                    st.rerun()

                active_list = next((l for l in user_lists if l.id == chosen_id), None)

        # Main Content Area
        if not active_list:
            st.info("👈 Create your first list in the sidebar to get started.")
        else:
            open_count = sum(1 for i in active_list.items if not i.is_done)
            total_count = len(active_list.items)

            # Header Row: List Title, Open Counter, Rename & Delete Controls
            head_col, action_col = st.columns([3, 2])
