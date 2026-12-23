from config import app, db
from models import User, Booking, Room, Photo

from flask import render_template, request
from flask import redirect, url_for
from flask_login import login_user, logout_user
from flask_login import login_required, current_user

from datetime import datetime, timedelta

# Правила
BUFFER = timedelta(minutes=15)          # буфер между бронями
WORK_START = 9                          # рабочие часы: с 9:00
WORK_END = 21                           # до 21:00
MIN_DURATION = timedelta(minutes=30)    # минимальная длительность брони
MAX_DURATION = timedelta(hours=4)       # максимальная длительность брони
MAX_ACTIVE_BOOKINGS = 3                 # лимит активных броней на пользователя
MAX_BOOKING_DAYS = timedelta(days=30)   # количество дней от текущей даты, которое определяет интервал бронирования в будущем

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
    if start > now + MAX_BOOKING_DAYS:
        return "Нельзя бронировать дальше, чем на 30 дней от текущей даты"
    if end - start < MIN_DURATION:
        return f"Минимальная длительность брони — {MIN_DURATION.seconds // 60} минут"
    if end - start > MAX_DURATION:
        return "Максимальная длительность брони — 4 часа"
    if start.hour < WORK_START or (end.hour > WORK_END or (end.hour == WORK_END and end.minute > 0)):
        return f"Рабочие часы: с {WORK_START}:00 до {WORK_END}:00"
    # if start.date() != end.date():
    #     return "Бронь не может пересекать полночь"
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
    return redirect(url_for("about"))


@app.route("/about")
def about():
    """О проекте."""
    return render_template("about.html")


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
    photos = db.session.scalars(db.select(Photo).filter_by(room_id=room.id).order_by(Photo.filename)).all()
    
    if request.method == "POST":

        year = datetime.now().year
        try:
            date = datetime.strptime(request.form["date"],"%d.%m")
            start_time = datetime.strptime(request.form["start_time"],"%H-%M")
            end_time = datetime.strptime(request.form["end_time"],"%H-%M")
        except(ValueError, TypeError):
            error = "Некорректный формат даты или времени"
            return render_template("book.html", room=room, photos=photos, error=error,
                                    date_value=request.form["date"],
                                    start_value=request.form["start_time"],
                                    end_value=request.form["end_time"])

        start = datetime(year, date.month, date.day, start_time.hour, start_time.minute)
        end = datetime(year, date.month, date.day, end_time.hour, end_time.minute)
        
        purpose = request.form.get("purpose", "")

        error = validate_booking(room, start, end)
        if error is None:
            if find_conflict(room.id, start, end):
                error = "Аудитория занята в это время (с учётом буфера 15 минут)"
        if error:
            return render_template("book.html", room=room, photos=photos, error=error,
                                    date_value=request.form["date"],
                                    start_value=request.form["start_time"],
                                    end_value=request.form["end_time"])

        booking = Booking(room_id=room.id, user_id=current_user.id,
                          start_time=start, end_time=end, purpose=purpose)
        db.session.add(booking)
        db.session.commit()
        return redirect(url_for("user"))

    return render_template("book.html", room=room, photos=photos)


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
                type=request.form["type"],
                capacity=int(request.form["capacity"]),
                equipment=request.form.get("equipment", ""),
            )
            db.session.add(room)
        elif action == "edit":
            room = db.get_or_404(Room, int(request.form["room_id"]))
            room.name = request.form["name"]
            room.type = request.form["type"]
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