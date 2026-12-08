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

# Правила
BUFFER = timedelta(minutes=15)          # буфер между бронями
WORK_START = 9                          # рабочие часы: с 9:00
WORK_END = 21                           # до 21:00
MIN_DURATION = timedelta(minutes=30)    # минимальная длительность брони
MAX_DURATION = timedelta(hours=4)       # максимальная длительность брони
MAX_ACTIVE_BOOKINGS = 3                 # лимит активных броней на пользователя

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"


# ---- Классы для БД (по схеме) ----

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    login = db.Column(db.String(50), unique=True)
    password_hash = db.Column(db.String(200))
    role = db.Column(db.String(10), default="user")  # 'user' | 'admin'

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def is_admin(self):
        return self.role == "admin"


class Room(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True)      # например "405"
    capacity = db.Column(db.Integer)                  # вместимость
    equipment = db.Column(db.String(200))             # "проектор, доска"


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
    # Сид-данные: первый зарегистрированный пользователь станет админом,
    # поэтому админа создаём сразу
    if db.session.scalar(db.select(User).filter_by(role="admin")) is None:
        admin = User(login="admin", role="admin")
        admin.set_password("admin")
        db.session.add(admin)
        db.session.commit()
    if db.session.scalar(db.select(Room)) is None:
        for name, cap, eq in [
            ("405", 30, "проектор, доска"),
            ("210", 15, "доска"),
            ("112", 50, "проектор, аудиосистема"),
        ]:
            db.session.add(Room(name=name, capacity=cap, equipment=eq))
        db.session.commit()


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


# ---- Вспомогательная логика (сервисный слой) ----

def find_conflict(room_id, start, end, exclude_id=None):
    """Ищет активную бронь этой аудитории, пересекающуюся с [start, end).
    Учитывает буфер: расширяет проверяемый интервал на BUFFER с обеих сторон."""
    query_start = start - BUFFER
    query_end = end + BUFFER
    query = db.select(Booking).filter(
        Booking.room_id == room_id,
        Booking.start_time < query_end,
        Booking.end_time > query_start,
    )
    if exclude_id is not None:
        query = query.filter(Booking.id != exclude_id)
    return db.session.scalar(query)


def validate_booking(room, start, end):
    """Проверяет заявку. Возвращает текст ошибки или None."""
    now = datetime.now()
    if end <= start:
        return "Конец брони должен быть позже начала"
    if start < now:
        return "Нельзя бронировать время в прошлом"
    if end - start < MIN_DURATION:
        return f"Минимальная длительность брони — {MIN_DURATION.seconds // 60} минут"
    if end - start > MAX_DURATION:
        return "Максимальная длительность брони — 4 часа"
    if start.hour < WORK_START or (end.hour > WORK_END or (end.hour == WORK_END and end.minute > 0)):
        return f"Рабочие часы: с {WORK_START}:00 до {WORK_END}:00"
    if start.date() != end.date():
        return "Бронь не может пересекать полночь"
    active_count = db.session.scalar(
        db.select(db.func.count(Booking.id)).filter(
            Booking.user_id == current_user.id,
            Booking.end_time > now,
        )
    )
    if active_count >= MAX_ACTIVE_BOOKINGS:
        return f"Превышен лимит активных броней ({MAX_ACTIVE_BOOKINGS})"
    return None


# ---- Маршруты ----

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        login = request.form["login"]
        if db.session.scalar(db.select(User).filter_by(login=login)):
            error = "Логин уже занят"
            return render_template("register.html", error=error)
        user = User(login=login, role="user")
        user.set_password(request.form["password"])
        db.session.add(user)
        db.session.commit()
        return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        login = request.form["login"]
        password = request.form["password"]
        query = db.select(User).filter_by(login=login)
        user = db.session.scalar(query)
        if user and user.check_password(password):
            login_user(user)
            return redirect(url_for("rooms"))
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
    upcoming = db.session.scalars(
        db.select(Booking).filter(
            Booking.end_time > now,
            Booking.start_time < now + timedelta(days=7),
        ).order_by(Booking.start_time)
    ).all()
    return render_template("rooms.html", rooms=rooms, upcoming=upcoming, now=now)


@app.route("/book/<int:room_id>", methods=["GET", "POST"])
@login_required
def book(room_id):
    """Забронировать аудиторию."""
    room = db.get_or_404(Room, room_id)
    if request.method == "POST":
        start = datetime.fromisoformat(request.form["start_time"])
        end = datetime.fromisoformat(request.form["end_time"])
        purpose = request.form.get("purpose", "")

        error = validate_booking(room, start, end)
        if error is None:
            if find_conflict(room.id, start, end):
                error = "Аудитория занята в это время (с учётом буфера 15 минут)"
        if error:
            return render_template("book.html", room=room, error=error,
                                   start_value=request.form["start_time"],
                                   end_value=request.form["end_time"])

        booking = Booking(room_id=room.id, user_id=current_user.id,
                          start_time=start, end_time=end, purpose=purpose)
        db.session.add(booking)
        db.session.commit()
        return redirect(url_for("user"))

    return render_template("book.html", room=room)


@app.route("/cancel/<int:booking_id>", methods=["POST"])
@login_required
def cancel(booking_id):
    """Отмена брони: свою — любой пользователь, чужую — только админ."""
    booking = db.get_or_404(Booking, booking_id)
    if booking.user_id != current_user.id and not current_user.is_admin():
        return redirect(url_for("rooms"))
    db.session.delete(booking)
    db.session.commit()
    return redirect(request.form.get("back", url_for("user")))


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


# ---- Админ-маршруты ----

def admin_required():
    if not current_user.is_admin():
        return redirect(url_for("rooms"))
    return None


@app.route("/admin/bookings")
@login_required
def admin_bookings():
    """Просмотр всех бронирований."""
    if admin_required():
        return redirect(url_for("rooms"))
    all_bookings = db.session.scalars(
        db.select(Booking).order_by(Booking.start_time)
    ).all()
    now = datetime.now()
    return render_template("admin_bookings.html", bookings=all_bookings, now=now)


@app.route("/admin/rooms", methods=["GET", "POST"])
@login_required
def admin_rooms():
    """Редактирование БД аудиторий: добавить, изменить, удалить."""
    if admin_required():
        return redirect(url_for("rooms"))

    if request.method == "POST":
        action = request.form.get("action")
        if action == "add":
            room = Room(
                name=request.form["name"],
                capacity=int(request.form["capacity"]),
                equipment=request.form.get("equipment", ""),
            )
            db.session.add(room)
        elif action == "edit":
            room = db.get_or_404(Room, int(request.form["room_id"]))
            room.name = request.form["name"]
            room.capacity = int(request.form["capacity"])
            room.equipment = request.form.get("equipment", "")
        elif action == "delete":
            room = db.get_or_404(Room, int(request.form["room_id"]))
            # Удалять можно, только если нет активных и будущих броней
            has_bookings = db.session.scalar(
                db.select(Booking.id).filter(
                    Booking.room_id == room.id,
                    Booking.end_time > datetime.now(),
                )
            )
            if has_bookings:
                rooms_list = db.session.scalars(db.select(Room)).all()
                return render_template("admin_rooms.html", rooms=rooms_list,
                                       error="У аудитории есть будущие брони — удаление запрещено")
            db.session.delete(room)
        db.session.commit()
        return redirect(url_for("admin_rooms"))

    rooms_list = db.session.scalars(db.select(Room)).all()
    return render_template("admin_rooms.html", rooms=rooms_list)


if __name__ == "__main__":
    app.run(debug=True)
