from config import app, db, login_manager

from flask_login import UserMixin
from werkzeug.security import generate_password_hash
from werkzeug.security import check_password_hash

import os
import re
from flask import current_app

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


class Photo(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("room.id"))
    filename = db.Column(db.String(255), nullable=False)
    room = db.relationship("Room", backref=db.backref("photos"))


class Room(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True)      # например "405"
    type = db.Column(db.String(50))                   # например "семинарская" или "поточная"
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


PHOTO_EXTENSIONS = ("jpg", "jpeg", "png", "webp") # Допустимые расширения — белый список

def get_room_photos(room_name: str) -> list[str]:
    """
    Найти фото аудитории по имени.

    Ищет в ROOM_PHOTOS_DIR файлы вида "{room_name}_{N}.{ext}",
    где N — целое число, ext — одно из PHOTO_EXTENSIONS.
    Возвращает отсортированный по N список имён файлов.
    """
    folder = current_app.config["ROOM_PHOTOS_DIR"]
    if not os.path.isdir(folder):
        return []

    # Экранируем имя аудитории: в нём могут быть пробелы, кириллица,
    # точки и т.п. — regex должен трактовать их буквально.
    ext_pattern = "|".join(PHOTO_EXTENSIONS)
    pattern = re.compile(
        rf"^{re.escape(room_name)}_(\d+)\.({ext_pattern})$",
        re.IGNORECASE,
    )

    result = []
    for filename in os.listdir(folder):
        match = pattern.match(filename)
        if match:
            number = int(match.group(1))
            result.append((number, filename))

    # Сортировка по номеру, а не по строке:
    # иначе "101_10.jpg" окажется раньше "101_2.jpg"
    result.sort(key=lambda pair: pair[0])
    return [filename for _, filename in result]

 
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
        for name, cap, type, eq in [
            ("203", 36, "семинарская аудитория", "меловая доска"),
            ("204", 36, "семинарская аудитория", "маркерная доска, интерактивная панель"),
            ("205", 48, "семинарская аудитория", "меловая доска"),
            ("210", 25, "компьютерный класс", "маркерная доска, проектор, техническое оборудование (компьютеры)"),
            ("215", 70, "поточная аудитория", "меловая доска, проектор, ноутбук"),
            ("216", 21, "компьютерный класс", "маркерная доска, проектор, техническое оборудование (компьютеры)"),
            ("219", 39, "семинарская аудитория", "меловая доска"),
            ("220", 70, "поточная аудитория", "меловая доска, проектор, ноутбук"),
            ("223", 20, "компьютерный класс", "маркерная доска, интерактивная панель, техническое оборудование (компьютеры)"),
            ("224", 45, "семинарская аудитория", "маркерная доска, проектор, ПК"),
            ("304", 35, "семинарская аудитория", "меловая доска, проектор, ноутбук"),
            ("306", 32, "семинарская аудитория", "меловая доска, проектор, ноутбук"),
            ("309", 42, "семинарская аудитория", "маркерная доска, проектор, ПК"),
            ("312", 40, "семинарская аудитория", "меловая доска")
        ]:
            db.session.add(Room(name=name, type=type, capacity=cap, equipment=eq))

    for room in db.session.scalars(db.select(Room)):
        existing = set(
            db.session.scalars(
                db.select(Photo.filename).filter_by(room_id=room.id)
            )
        )
        for room in db.session.scalars(db.select(Room)):
            room_photos = get_room_photos(room.name)
            for room_photo in room_photos:
                db.session.add(Photo(room_id=room.id, filename=room_photo))

    seen = set()
    for photo in db.session.scalars(db.select(Photo)).all():
        key = (photo.room_id, photo.filename)
        if key in seen:
            db.session.delete(photo)
        else:
            seen.add(key)
    
    db.session.commit()

 
@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))