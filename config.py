from pathlib import Path
 
from flask import Flask
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy

# ---- Конфигурация ----

BASE_DIR = Path(__file__).parent
DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "booking.db"
ROOM_PHOTOS_DIR = BASE_DIR / "static" / "images" # Путь к фотографиям аудиторий

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev"
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{DB_PATH}"
app.config["SQLALCHEMY_ECHO"] = True
app.config["ROOM_PHOTOS_DIR"] = str(ROOM_PHOTOS_DIR)

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"