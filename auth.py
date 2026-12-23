
from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import UserMixin, login_user, logout_user, login_required
from werkzeug.security import generate_password_hash, check_password_hash
from db import get_connection

auth = Blueprint('auth', __name__)


class User(UserMixin):
    def __init__(self, user_id, name, email, role):
        self.id = user_id
        self.name = name
        self.email = email
        self.role = role


@auth.record_once
def setup_login(state):
    from flask_login import LoginManager

    login_manager = state.app.extensions.get('login_manager')

    @login_manager.user_loader
    def load_user(user_id):
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute(
                "SELECT user_id, name, email, role FROM users WHERE user_id=%s",
                (user_id,)
            )
            data = cursor.fetchone()

            if data:
                return User(
                    data['user_id'],
                    data['name'],
                    data['email'],
                    data['role']
                )
            return None
        finally:
            cursor.close()
            conn.close()


@auth.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form['name']
        email = request.form['email']
        password = request.form['password']
        role = 'Tester'

        conn = get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute(
    """
    INSERT INTO users (name, email, password, role)
    VALUES (%s, %s, %s, %s)
    """,
    (name, email, generate_password_hash(password), role)
)     
            conn.commit()
            flash('Registration successful! Please log in.')
            return redirect(url_for('auth.login'))

        except Exception:
            conn.rollback()
            flash('Email already exists or registration failed.')

        finally:
            cursor.close()
            conn.close()

    return render_template('register.html')


@auth.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']

        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            cursor.execute(
                "SELECT * FROM users WHERE email=%s", (email,)
            )
            data = cursor.fetchone()
        finally:
            cursor.close()
            conn.close()

        if data and check_password_hash(data['password'], password):
            user = User(
                data['user_id'],
                data['name'],
                data['email'],
                data['role']
            )
            login_user(user)
            flash('Login successful!')
            return redirect(url_for('home'))

        flash('Invalid email or password.')

    return render_template('login.html')


@auth.route('/logout')
@login_required
def logout():
    logout_user()
    flash('You have been logged out.')
    return redirect(url_for('auth.login'))
