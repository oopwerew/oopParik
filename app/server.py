#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LUMIÈRE — Flask сервер и REST API.
"""
import os
from pathlib import Path
from flask import Flask, jsonify, render_template, request, session

from .auth import AuthError, AuthService
from .config import Config
from .database import Database
from .repositories import (
    BookingRepository,
    CategoryRepository,
    ServiceRepository,
    UserRepository,
)


def create_app(config: Config = None) -> Flask:
    base_dir = Path(__file__).resolve().parent.parent
    template_dir = base_dir / "templates"
    static_dir = base_dir / "static"

    app = Flask(
        __name__,
        template_folder=str(template_dir),
        static_folder=str(static_dir),
        static_url_path="/static",
    )

    if config is None:
        config = Config()

    app.config["SECRET_KEY"] = config.secret_key
    app.config["CONFIG"] = config
    app.config["PORT"] = config.app_port

    # Инициализация БД и сервисов
    db = Database(config)
    users_repo = UserRepository(db)
    categories_repo = CategoryRepository(db)
    services_repo = ServiceRepository(db)
    bookings_repo = BookingRepository(db)
    auth_service = AuthService(users_repo)

    app.extensions["db"] = db
    app.extensions["users"] = users_repo
    app.extensions["categories"] = categories_repo
    app.extensions["services"] = services_repo
    app.extensions["bookings"] = bookings_repo
    app.extensions["auth"] = auth_service

    # =========================================================================
    # CORS поддержка для любых клиентов и браузеров
    # =========================================================================
    @app.after_request
    def add_cors_headers(response):
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-User-Login, X-User-Id, Authorization"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
        return response

    @app.route("/api/<path:subpath>", methods=["OPTIONS"])
    def options_handler(subpath):
        return jsonify({"ok": True}), 200

    def is_admin_request() -> bool:
        """Проверка прав администратора (по сессии, заголовкам или телу запроса)."""
        if session.get("is_admin"):
            return True
        header_login = str(request.headers.get("X-User-Login", "")).strip().lower()
        if header_login == "admin":
            return True
        data = request.get_json(silent=True) or {}
        if str(data.get("userLogin", "")).strip().lower() == "admin":
            return True
        if str(data.get("adminLogin", "")).strip().lower() == "admin":
            return True
        if str(request.args.get("admin", "")).strip().lower() in ("1", "true", "admin"):
            return True
        return False

    # =========================================================================
    # Главная страница (Веб-интерфейс парикмахерской)
    # =========================================================================
    @app.route("/")
    def index():
        return render_template("index.html")

    # =========================================================================
    # API: Авторизация и регистрация
    # =========================================================================
    @app.route("/api/auth/register", methods=["POST"])
    def register():
        data = request.get_json(silent=True) or {}
        name = str(data.get("name", "")).strip()
        phone = str(data.get("phone", "")).strip()
        login = str(data.get("login", "")).strip()
        password = str(data.get("password", ""))

        if not (name and phone and login and password):
            return jsonify({"ok": False, "error": "Заполните все поля"}), 400

        try:
            user = auth_service.register(name, phone, login, password)
            session["user_id"] = user.id
            session["login"] = user.login
            session["is_admin"] = (user.login == "admin")
            return jsonify({"ok": True, "user": user.to_dict()}), 201
        except AuthError as err:
            status = 409 if "занят" in str(err) else 400
            return jsonify({"ok": False, "error": str(err)}), status
        except Exception as err:
            return jsonify({"ok": False, "error": f"Ошибка сервера: {err}"}), 500

    @app.route("/api/auth/login", methods=["POST"])
    def login():
        data = request.get_json(silent=True) or {}
        login_val = str(data.get("login", "")).strip()
        password = str(data.get("password", ""))

        if not (login_val and password):
            return jsonify({"ok": False, "error": "Укажите логин и пароль"}), 400

        try:
            user = auth_service.login(login_val, password)
            session["user_id"] = user.id
            session["login"] = user.login
            session["is_admin"] = (user.login == "admin")
            return jsonify({"ok": True, "user": user.to_dict()}), 200
        except AuthError as err:
            return jsonify({"ok": False, "error": str(err)}), 401
        except Exception as err:
            return jsonify({"ok": False, "error": f"Ошибка сервера: {err}"}), 500

    @app.route("/api/auth/logout", methods=["POST"])
    def logout():
        session.clear()
        return jsonify({"ok": True}), 200

    # =========================================================================
    # API: Каталог услуг
    # =========================================================================
    @app.route("/api/services", methods=["GET"])
    def get_services():
        try:
            items = services_repo.all()
            return jsonify({"ok": True, "services": [s.to_dict() for s in items]}), 200
        except Exception as err:
            return jsonify({"ok": False, "error": f"Ошибка загрузки каталога: {err}"}), 500

    @app.route("/api/services", methods=["POST"])
    def add_service():
        if not is_admin_request():
            return jsonify({
                "ok": False,
                "error": "Доступ запрещен. Только администратор (логин: admin) может добавлять услуги."
            }), 403

        data = request.get_json(silent=True) or {}
        title = str(data.get("title", "")).strip()
        category_name = str(data.get("category", "")).strip()

        try:
            price = float(data.get("price", 0))
        except (ValueError, TypeError):
            return jsonify({"ok": False, "error": "Неверная цена"}), 400

        if not title or not category_name or price < 0:
            return jsonify({"ok": False, "error": "Укажите название, категорию и цену"}), 400

        duration = str(data.get("duration", "")).strip()
        desc = str(data.get("desc", "")).strip()
        emoji = str(data.get("emoji", "")).strip() or "✨"
        image = str(data.get("image", "")).strip()

        try:
            cat_id = categories_repo.find_or_create(category_name)
            service = services_repo.create(
                category_id=cat_id,
                title=title,
                price=price,
                duration=duration,
                description=desc,
                emoji=emoji,
                image_url=image,
            )
            return jsonify({"ok": True, "service": service.to_dict()}), 201
        except Exception as err:
            return jsonify({"ok": False, "error": f"Ошибка добавления услуги: {err}"}), 500

    @app.route("/api/services/<int:service_id>", methods=["DELETE"])
    def delete_service(service_id: int):
        if not is_admin_request():
            return jsonify({
                "ok": False,
                "error": "Доступ запрещен. Только администратор (логин: admin) может удалять услуги."
            }), 403

        try:
            ok = services_repo.delete(service_id)
            if ok:
                return jsonify({"ok": True}), 200
            return jsonify({"ok": False, "error": "Услуга не найдена"}), 404
        except Exception as err:
            return jsonify({"ok": False, "error": f"Ошибка удаления: {err}"}), 500

    @app.route("/api/services/recalculate", methods=["POST"])
    def recalculate_services():
        """Массовый перерасчет цен через прямой SQL-запрос (только для admin)."""
        if not is_admin_request():
            return jsonify({
                "ok": False,
                "error": "Доступ запрещен. Только администратор (логин: admin) может пересчитывать цены."
            }), 403

        data = request.get_json(silent=True) or {}
        try:
            max_threshold = float(data.get("maxThreshold", data.get("threshold", 0)))
            new_price = float(data.get("newPrice", 0))
        except (ValueError, TypeError):
            return jsonify({"ok": False, "error": "Укажите корректные числовые значения порога и новой цены"}), 400

        min_threshold_val = data.get("minThreshold")
        min_threshold = None
        if min_threshold_val is not None and str(min_threshold_val).strip() != "":
            try:
                min_threshold = float(min_threshold_val)
            except (ValueError, TypeError):
                min_threshold = None

        if max_threshold <= 0 or new_price <= 0:
            return jsonify({"ok": False, "error": "Порог цены и новая цена должны быть больше 0"}), 400

        try:
            count, executed_sql = services_repo.recalculate_prices(
                max_threshold=max_threshold,
                new_price=new_price,
                min_threshold=min_threshold,
            )
            updated_services = services_repo.all()
            return jsonify({
                "ok": True,
                "updatedCount": count,
                "executedSql": executed_sql,
                "services": [s.to_dict() for s in updated_services],
                "message": f"Выполнен SQL-запрос. Обновлено услуг: {count}",
            }), 200
        except Exception as err:
            return jsonify({"ok": False, "error": f"Ошибка перерасчета цен в БД: {err}"}), 500

    # =========================================================================
    # API: Записи клиентов
    # =========================================================================
    @app.route("/api/bookings", methods=["GET"])
    def get_bookings():
        user_id = request.args.get("userId", type=int)
        date_val = request.args.get("date")
        master_val = request.args.get("master")

        # Если передан конкретный userId, возвращаем историю визитов данного клиента
        if user_id:
            try:
                items = bookings_repo.find_by_user(user_id)
                return jsonify({"ok": True, "bookings": [b.to_dict() for b in items]}), 200
            except Exception as err:
                return jsonify({"ok": False, "error": f"Ошибка загрузки записей: {err}"}), 500

        # Если userId не передан, просмотр журнала всех записей салона доступен только администратору
        if not is_admin_request():
            return jsonify({"ok": False, "error": "Нужен userId"}), 400

        try:
            items = bookings_repo.find_all(date=date_val, master=master_val)
            return jsonify({
                "ok": True,
                "bookings": [b.to_dict() for b in items],
                "total": len(items),
            }), 200
        except Exception as err:
            return jsonify({"ok": False, "error": f"Ошибка загрузки записей салона: {err}"}), 500

    @app.route("/api/bookings", methods=["POST"])
    def create_booking():
        data = request.get_json(silent=True) or {}
        service_id = data.get("serviceId")
        if not service_id:
            return jsonify({"ok": False, "error": "Укажите услугу"}), 400

        try:
            service = services_repo.get(int(service_id))
        except (ValueError, TypeError):
            return jsonify({"ok": False, "error": "Неверный ID услуги"}), 400

        if not service:
            return jsonify({"ok": False, "error": "Услуга не найдена"}), 404

        client_name = str(data.get("clientName", "")).strip()
        client_phone = str(data.get("clientPhone", "")).strip()
        master = str(data.get("master", "")).strip()
        date_val = str(data.get("date", "")).strip()
        time_val = str(data.get("time", "")).strip()

        if not (client_name and client_phone and master and date_val and time_val):
            return jsonify({"ok": False, "error": "Заполните все поля записи"}), 400

        user_id = data.get("userId")
        user_id = int(user_id) if user_id else None

        # Расчет начисления и списания бонусных баллов (кешбэк 5%)
        points_used = 0
        points_earned = 0
        final_price = service.price
        new_balance = 0

        if user_id:
            user_balance = users_repo.get_points(user_id)
            use_points = bool(data.get("usePoints"))
            requested_points = int(data.get("pointsToUse", 0)) if use_points else 0
            if use_points and requested_points <= 0:
                requested_points = user_balance

            if requested_points > 0:
                points_used = min(user_balance, int(service.price), requested_points)
                final_price = max(0.0, service.price - points_used)

            # Начисляем 5% от итоговой суммы (минимум 10 баллов)
            points_earned = max(10, int(final_price * 0.05))
            delta = points_earned - points_used
            new_balance = users_repo.add_points(user_id, delta)

        try:
            booking = bookings_repo.create(
                user_id=user_id,
                service=service,
                client_name=client_name,
                client_phone=client_phone,
                master=master,
                date=date_val,
                time=time_val,
                price=final_price,
                points_earned=points_earned,
                points_used=points_used,
            )
            return jsonify({
                "ok": True,
                "booking": booking.to_dict(),
                "pointsEarned": points_earned,
                "pointsUsed": points_used,
                "userPoints": new_balance,
            }), 201
        except Exception as err:
            return jsonify({"ok": False, "error": f"Ошибка создания записи: {err}"}), 500

    @app.route("/api/user/points", methods=["GET"])
    def get_user_points():
        user_id = request.args.get("userId", type=int) or session.get("user_id")
        if not user_id:
            return jsonify({"ok": False, "error": "Нужен userId"}), 400
        balance = users_repo.get_points(user_id)
        return jsonify({"ok": True, "points": balance}), 200

    @app.route("/api/bookings/<int:booking_id>", methods=["DELETE"])
    def delete_booking(booking_id: int):
        try:
            booking = bookings_repo.get(booking_id)
            if not booking:
                return jsonify({"ok": False, "error": "Запись не найдена"}), 404

            # Пользователь может отменять только свои записи, администратор — любые
            if not is_admin_request() and session.get("user_id") and booking.user_id != session.get("user_id"):
                return jsonify({"ok": False, "error": "Нельзя отменить чужую запись"}), 403

            if booking.user_id:
                # Возвращаем списанные баллы и отзываем начисленные
                users_repo.add_points(booking.user_id, booking.points_used - booking.points_earned)

            ok = bookings_repo.delete(booking_id)
            if ok:
                return jsonify({"ok": True}), 200
            return jsonify({"ok": False, "error": "Запись не найдена"}), 404
        except Exception as err:
            return jsonify({"ok": False, "error": f"Ошибка отмены записи: {err}"}), 500

    return app
