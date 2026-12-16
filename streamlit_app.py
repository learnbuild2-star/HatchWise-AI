import os
from pathlib import Path
from typing import Optional
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Form, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy import create_engine, Column, Integer, String, Boolean, ForeignKey
from sqlalchemy.orm import sessionmaker, declarative_base, relationship, Session
from sqlalchemy.pool import NullPool
from passlib.context import CryptContext
from dotenv import load_dotenv

load_dotenv()

# 1. Database URL normalization
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:////tmp/todo.db")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

if DATABASE_URL.startswith("sqlite"):
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
else:
    engine = create_engine(
        DATABASE_URL,
        poolclass=NullPool,
        connect_args={"sslmode": "require"},
    )

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# 2. Models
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

_tables_created = False

def ensure_tables():
    global _tables_created
    if not _tables_created:
        Base.metadata.create_all(bind=engine)
        _tables_created = True

@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_tables()
    yield

# 3. App & Security setup
app = FastAPI(lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=os.getenv("SECRET_KEY", "change-me-in-production"))
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

def get_db():
    ensure_tables()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def get_current_user(request: Request, db: Session) -> Optional[User]:
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    return db.query(User).filter(User.id == user_id).first()

# --- Auth Routes ---
@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, error: Optional[str] = None):
    return templates.TemplateResponse("login.html", {"request": request, "error": error})

@app.post("/login")
def login_submit(request: Request, email: str = Form(...), password: str = Form(...), action: str = Form(...), db: Session = Depends(get_db)):
    email = email.strip().lower()
    user = db.query(User).filter(User.email == email).first()

    if action == "signup":
        if user:
            return RedirectResponse("/login?error=Email+already+registered", status_code=303)
        new_user = User(email=email, hashed_password=pwd_context.hash(password))
        db.add(new_user)
        db.commit()
        db.refresh(new_user)
        request.session["user_id"] = new_user.id
        return RedirectResponse("/", status_code=303)

    if not user or not pwd_context.verify(password, user.hashed_password):
        return RedirectResponse("/login?error=Invalid+email+or+password", status_code=303)

    request.session["user_id"] = user.id
    return RedirectResponse("/", status_code=303)

@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)

# --- Dashboard & CRUD Routes ---
@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, list_id: Optional[int] = None, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)

    lists = db.query(TodoList).filter(TodoList.user_id == user.id).all()
    active_list = next((l for l in lists if l.id == list_id), lists[0] if lists else None)
    return templates.TemplateResponse("index.html", {
        "request": request,
        "user": user,
        "lists": lists,
        "active_list": active_list,
    })

@app.post("/lists")
def create_list(request: Request, name: str = Form(...), db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    new_list = TodoList(name=name.strip(), user_id=user.id)
    db.add(new_list)
    db.commit()
    db.refresh(new_list)
    return RedirectResponse(f"/?list_id={new_list.id}", status_code=303)

@app.post("/lists/{list_id}/delete")
def delete_list(list_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    todo_list = db.query(TodoList).filter(TodoList.id == list_id, TodoList.user_id == user.id).first()
    if todo_list:
        db.delete(todo_list)
        db.commit()
    return RedirectResponse("/", status_code=303)

@app.post("/lists/{list_id}/items")
def add_item(list_id: int, request: Request, content: str = Form(...), db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    todo_list = db.query(TodoList).filter(TodoList.id == list_id, TodoList.user_id == user.id).first()
    if todo_list and content.strip():
        db.add(TodoItem(content=content.strip(), list_id=list_id))
        db.commit()
    return RedirectResponse(f"/?list_id={list_id}", status_code=303)

@app.post("/items/{item_id}/toggle")
def toggle_item(item_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    item = db.query(TodoItem).join(TodoList).filter(TodoItem.id == item_id, TodoList.user_id == user.id).first()
    if item:
        item.is_done = not item.is_done
        db.commit()
        return RedirectResponse(f"/?list_id={item.list_id}", status_code=303)
    return RedirectResponse("/", status_code=303)

@app.post("/items/{item_id}/delete")
def delete_item(item_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    item = db.query(TodoItem).join(TodoList).filter(TodoItem.id == item_id, TodoList.user_id == user.id).first()
    if item:
        list_id = item.list_id
        db.delete(item)
        db.commit()
        return RedirectResponse(f"/?list_id={list_id}", status_code=303)
    return RedirectResponse("/", status_code=303)
