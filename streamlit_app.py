import os
import bcrypt
import streamlit as st
from sqlalchemy import create_engine, Column, Integer, String, Boolean, ForeignKey
from sqlalchemy.orm import sessionmaker, declarative_base, relationship
from sqlalchemy.pool import NullPool
from dotenv import load_dotenv

load_dotenv()

# 1. Database Connection (Reads from Streamlit Secrets or local .env)
DATABASE_URL = st.secrets.get("DATABASE_URL", os.getenv("DATABASE_URL", "sqlite:///./todo.db"))
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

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

# 2. Models (Compatible with your existing Supabase tables)
class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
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

# 3. Password Helpers
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))

# 4. UI & App Logic
st.set_page_config(page_title="ATF To-Do", page_icon="✅", layout="wide")

if "user_id" not in st.session_state:
    st.session_state.user_id = None

db = SessionLocal()

try:
    # --- Login / Signup View ---
    if not st.session_state.user_id:
        st.title("ATF To-Do")
        tab_login, tab_signup = st.tabs(["Log In", "Sign Up"])

        with tab_login:
            with st.form("login_form"):
                email = st.text_input("Email").strip().lower()
                password = st.text_input("Password", type="password")
                if st.form_submit_button("Log In", use_container_width=True):
                    user = db.query(User).filter(User.email == email).first()
                    if user and verify_password(password, user.hashed_password):
                        st.session_state.user_id = user.id
                        st.rerun()
                    else:
                        st.error("Invalid email or password.")

        with tab_signup:
            with st.form("signup_form"):
                new_email = st.text_input("Email").strip().lower()
                new_password = st.text_input("Password", type="password")
                if st.form_submit_button("Create Account", use_container_width=True):
                    if not new_email or not new_password:
                        st.error("Please enter both email and password.")
                    elif db.query(User).filter(User.email == new_email).first():
                        st.error("Email already registered.")
                    else:
                        user = User(email=new_email, hashed_password=hash_password(new_password))
                        db.add(user)
                        db.commit()
                        db.refresh(user)
                        st.session_state.user_id = user.id
                        st.rerun()

    # --- Dashboard View ---
    else:
        user = db.query(User).filter(User.id == st.session_state.user_id).first()
        if not user:
            st.session_state.user_id = None
            st.rerun()

        with st.sidebar:
            st.write(f"Signed in as **{user.email}**")
            if st.button("Log Out", use_container_width=True):
                st.session_state.user_id = None
                st.rerun()

            st.divider()
            st.subheader("My Lists")

            with st.form("new_list_form", clear_on_submit=True):
                list_name = st.text_input("New list name", label_visibility="collapsed", placeholder="New list...")
                if st.form_submit_button("Add List", use_container_width=True) and list_name.strip():
                    new_lst = TodoList(name=list_name.strip(), user_id=user.id)
                    db.add(new_lst)
                    db.commit()
                    st.rerun()

            lists = db.query(TodoList).filter(TodoList.user_id == user.id).all()
            selected_list = None
            if lists:
                list_options = {lst.id: lst.name for lst in lists}
                selected_id = st.radio(
                    "Select a list",
                    options=list(list_options.keys()),
                    format_func=lambda x: list_options[x],
                    label_visibility="collapsed",
                )
                selected_list = next((l for l in lists if l.id == selected_id), None)

        if not selected_list:
            st.info("Create a list in the sidebar to get started.")
        else:
            col_title, col_del = st.columns([5, 1])
            col_title.header(selected_list.name)
            if col_del.button("Delete List", type="secondary"):
                db.delete(selected_list)
                db.commit()
                st.rerun()

            with st.form("add_item_form", clear_on_submit=True):
                c1, c2 = st.columns([5, 1])
                item_text = c1.text_input("New task", label_visibility="collapsed", placeholder="Add a task...")
                if c2.form_submit_button("Add Item", use_container_width=True) and item_text.strip():
                    db.add(TodoItem(content=item_text.strip(), list_id=selected_list.id))
                    db.commit()
                    st.rerun()

            items = sorted(selected_list.items, key=lambda i: (i.is_done, i.id))
            for item in items:
                c_chk, c_txt, c_rm = st.columns([0.5, 8, 1])
                checked = c_chk.checkbox("Done", value=item.is_done, key=f"chk_{item.id}", label_visibility="collapsed")
                if checked != item.is_done:
                    item.is_done = checked
                    db.commit()
                    st.rerun()

                c_txt.markdown(f"~~{item.content}~~" if item.is_done else item.content)

                if c_rm.button("✕", key=f"del_{item.id}"):
                    db.delete(item)
                    db.commit()
                    st.rerun()
finally:
    db.close()
