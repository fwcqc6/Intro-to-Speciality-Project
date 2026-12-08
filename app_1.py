from datetime import datetime, timedelta

from flask import Flask, render_template, request
from flask import redirect, url_for
from flask_login import LoginManager, UserMixin
from flask_login import login_user, logout_user
from flask_login import login_required, current_user
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash
from werkzeug.security import check_password_hash
from pathlib import Path

# ---- Конфигурация ----

DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "booking.db"

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev"
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{DB_PATH}"
app.config["SQLALCHEMY_ECHO"] = True
db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"


# ---- Классы для БД (по схеме) ----

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True)
    password_hash = db.Column(db.String(200))
    role = db.Column(db.String(10), default="user")  # 'user' | 'admin'
    
    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Room(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True)
    capacity = db.Column(db.Integer)
    equipment = db.Column(db.String(200))

class Booking(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("room.id"))
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    start_time = db.Column(db.DateTime)
    end_time = db.Column(db.DateTime)
    purpose = db.Column(db.String(200))

    user = db.relationship("User", backref="bookings")
    room = db.relationship("Room", backref="bookings")


with app.app_context():
    db.create_all()
    if db.session.scalar(db.select(Room)) is None:
        for name, cap, eq in [
            ("210", 30, "проектор, доска"),
            ("203", 15, "доска"),
            ("220", 50, "проектор, доска"),
        ]:
            db.session.add(Room(name=name, capacity=cap, equipment=eq))
    db.session.commit()


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


# ---- Вспомогательная логика (сервисный слой) ----

# TODO: написать функции find_conflict() и validate_booking()


# ---- Маршруты ----

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        login = request.form["login"] #
        if db.session.scalar(db.select(User).filter_by(login=login)):
            error = "Логин уже занят"
            return render_template("register.html", error=error) #
        user = User(username=request.form["username"])
        user.set_password(request.form["password"])
        db.session.add(user)
        db.session.commit()
        return redirect(url_for("index"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form["username"]
        password = request.form["password"]
        query = db.select(User).filter_by(username=username)
        user = db.session.scalar(query)
        if user and user.check_password(password):
            login_user(user)
            return redirect(url_for("index"))
        error = "Неверный логин или пароль"
        return render_template("login.html", error=error)
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    logout_user()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def index():
    return redirect(url_for("rooms"))


@app.route("/rooms")
@login_required
def rooms():
    """Список всех аудиторий с их будущими занятыми слотами."""
    rooms = db.session.scalars(db.select(Room)).all()
    now = datetime.now()
    upcoming = [] # дописать
    return render_template("rooms.html", rooms=rooms, upcoming=upcoming, now=now)


@app.route("/book<int:room_id>", methods=["GET", "POST"])
@login_required
def book(room_id):
    """Забронировать аудиторию."""
    room = db.get_or_404(room_id)
    if request.method == "POST":
        start = datetime.fromisoformat(request.form["start_time"])
        end = datetime.fromisoformat(request.form["end_time"])
        purpose = request.form.get("purpose", "")

        # TODO: Реализовать проверку времени
        
        booking = Booking(room_id=room.id, user_id=current_user.id,
                                  start_time=start, end_time=end, purpose=purpose)
        db.session.add(booking)
        db.session.commit()
        return redirect(url_for("user"))
    return render_template("book.html", room=room)


# TODO: Написать функцию отмены брони


@app.route("/user")
@login_required
def user():
    """Личный кабинет: мои брони."""
    my_bookings = db.session.scalars(
        db.select(Booking).filter_by(user_id=current_user.id)
        .order_by(Booking.start_time)
    ).all()
    now = datetime.now()
    return render_template("user.html", bookings=my_bookings, now=now)

# TODO: После реализации роли администратора в классе User и app.app_context() написать маршруты администратора

if __name__ == "__main__":
    app.run(debug=True)
