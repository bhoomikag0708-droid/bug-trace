import csv
from flask import make_response
from auth import auth
from db import get_connection
import os
from dotenv import load_dotenv
from flask import Flask, render_template, request, redirect
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from flask_login import LoginManager, login_required, current_user
from flask import abort


load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY")

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'auth.login'

app.extensions['login_manager'] = login_manager

app.register_blueprint(auth)


# HOME PAGE
@app.route('/')
def home():
    return render_template('index.html')


# REPORT BUG + DUPLICATE DETECTION + TIME ESTIMATION
@app.route('/report', methods=['POST'])
@login_required
def report_bug():

    title = request.form['title']
    description = request.form['description']
    severity = request.form['severity']
    reported_by = request.form['reported_by']

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        # Duplicate detection
        cursor.execute(
            "SELECT bug_id, title, description FROM bugs"
        )
        existing_bugs = cursor.fetchall()

        new_text = title + " " + description
        similar_bugs = []

        if existing_bugs:
            old_texts = [
                bug['title'] + " " + bug['description']
                for bug in existing_bugs
            ]

            all_texts = old_texts + [new_text]

            vectorizer = TfidfVectorizer()
            vectors = vectorizer.fit_transform(all_texts)

            scores = cosine_similarity(
                vectors[-1], vectors[:-1]
            )[0]

            for i, score in enumerate(scores):
                if score >= 0.70:
                    similar_bugs.append({
                        'bug_id': existing_bugs[i]['bug_id'],
                        'title': existing_bugs[i]['title'],
                        'similarity': round(score * 100, 2)
                    })

        if similar_bugs:
            return render_template(
                'index.html',
                message="Possible duplicate bug detected!",
                similar_bugs=similar_bugs
            )

        # Count resolved bugs with valid timestamps
        cursor.execute("""
            SELECT COUNT(*) AS total
            FROM bugs
            WHERE status = 'Resolved'
            AND resolved_at IS NOT NULL
            AND created_at IS NOT NULL
        """)

        count_result = cursor.fetchone()
        estimated_hours = None

        # Predict only when at least 3 resolved bugs exist
        if count_result['total'] >= 3:

            cursor.execute("""
                SELECT AVG(
                    TIMESTAMPDIFF(SECOND, created_at, resolved_at)
                ) / 3600 AS avg_hours
                FROM bugs
                WHERE severity = %s
                AND status = 'Resolved'
                AND resolved_at IS NOT NULL
            """, (severity,))

            result = cursor.fetchone()
            estimated_hours = result['avg_hours']

            # Use overall average if severity history is unavailable
            if estimated_hours is None:
                cursor.execute("""
                    SELECT AVG(
                        TIMESTAMPDIFF(SECOND, created_at, resolved_at)
                    ) / 3600 AS avg_hours
                    FROM bugs
                    WHERE status = 'Resolved'
                    AND resolved_at IS NOT NULL
                """)

                result = cursor.fetchone()
                estimated_hours = result['avg_hours']

            if estimated_hours is not None:
                estimated_hours = round(float(estimated_hours), 2)

        # Insert new bug
        cursor.execute("""
            INSERT INTO bugs
            (title, description, severity, reported_by,
             estimated_resolution_hours)
            VALUES (%s, %s, %s, %s, %s)
        """, (
            title,
            description,
            severity,
            reported_by,
            estimated_hours
        ))

        conn.commit()

        message = "Bug reported successfully!"

        return render_template(
            'index.html',
            message=message,
            estimated_hours=estimated_hours
        )

    except Exception as e:
        if conn:
            conn.rollback()

        return render_template(
            'index.html',
            message=f"Error: {e}"
        )

    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


@app.route('/bugs')
@login_required
def view_bugs():

    search = request.args.get('search', '')
    status = request.args.get('status', '')

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        query = """
            SELECT *,
            CASE
                WHEN status = 'Resolved'
                AND resolved_at IS NOT NULL
                THEN ROUND(
                    TIMESTAMPDIFF(
                        SECOND, created_at, resolved_at
                    ) / 3600, 2
                )
                ELSE NULL
            END AS actual_resolution_hours
            FROM bugs
            WHERE 1=1
        """

        values = []

        if search:
            query += " AND (title LIKE %s OR description LIKE %s)"
            values.extend([f"%{search}%", f"%{search}%"])

        if status:
            query += " AND status = %s"
            values.append(status)

        query += " ORDER BY created_at DESC"

        cursor.execute(query, values)
        bugs = cursor.fetchall()

    finally:
        cursor.close()
        conn.close()

    return render_template(
        'bugs.html',
        bugs=bugs,
        search=search,
        status=status
    )




@app.route('/dashboard')
@login_required
def dashboard():

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        # Total bugs
        cursor.execute("SELECT COUNT(*) AS total FROM bugs")
        total = cursor.fetchone()['total']
        

        # Bugs by status
        cursor.execute("""
            SELECT status, COUNT(*) AS count
            FROM bugs
            GROUP BY status
        """)
        status_data = cursor.fetchall()

        # Bugs by severity
        cursor.execute("""
            SELECT severity, COUNT(*) AS count
            FROM bugs
            GROUP BY severity
        """)
        severity_data = cursor.fetchall()

        # Average actual resolution time
        cursor.execute("""
            SELECT ROUND(
                AVG(TIMESTAMPDIFF(SECOND, created_at, resolved_at)) / 3600,
                2
            ) AS avg_hours
            FROM bugs
            WHERE status = 'Resolved'
            AND resolved_at IS NOT NULL
            AND resolved_at >= created_at
        """)
        avg_hours = cursor.fetchone()['avg_hours']

        # Recurring bugs
        cursor.execute("""
            SELECT title, COUNT(*) AS occurrences
            FROM bugs
            GROUP BY title
            HAVING COUNT(*) > 1
            ORDER BY occurrences DESC
        """)
        recurring_bugs = cursor.fetchall()

        # Resolution performance
        cursor.execute("""
            SELECT
                COUNT(*) AS compared_bugs,
                SUM(CASE
                    WHEN actual_hours <= estimated_resolution_hours
                    THEN 1 ELSE 0
                END) AS within_estimate,
                SUM(CASE
                    WHEN actual_hours > estimated_resolution_hours
                    THEN 1 ELSE 0
                END) AS exceeded_estimate,
                ROUND(
                    AVG(actual_hours - estimated_resolution_hours), 2
                ) AS average_difference
            FROM (
                SELECT
                    estimated_resolution_hours,
                    TIMESTAMPDIFF(
                        SECOND, created_at, resolved_at
                    ) / 3600 AS actual_hours
                FROM bugs
                WHERE status = 'Resolved'
                AND resolved_at IS NOT NULL
                AND resolved_at >= created_at
                AND estimated_resolution_hours IS NOT NULL
            ) AS resolution_data
        """)
        performance = cursor.fetchone()

        # Monthly reported bugs
        cursor.execute("""
            SELECT
                DATE_FORMAT(created_at, '%Y-%m') AS month,
                COUNT(*) AS reported
            FROM bugs
            GROUP BY DATE_FORMAT(created_at, '%Y-%m')
            ORDER BY month
        """)
        reported_trends = cursor.fetchall()

        # Monthly resolved bugs
        cursor.execute("""
            SELECT
                DATE_FORMAT(resolved_at, '%Y-%m') AS month,
                COUNT(*) AS resolved
            FROM bugs
            WHERE status = 'Resolved'
            AND resolved_at IS NOT NULL
            GROUP BY DATE_FORMAT(resolved_at, '%Y-%m')
            ORDER BY month
        """)
        resolved_trends = cursor.fetchall()

        # Combine monthly results
        trend_map = {}

        for item in reported_trends:
            trend_map[item['month']] = {
                'month': item['month'],
                'reported': item['reported'],
                'resolved': 0
            }

        for item in resolved_trends:
            if item['month'] not in trend_map:
                trend_map[item['month']] = {
                    'month': item['month'],
                    'reported': 0,
                    'resolved': item['resolved']
                }
            else:
                trend_map[item['month']]['resolved'] = item['resolved']

        monthly_trends = sorted(
            trend_map.values(),
            key=lambda x: x['month']
        )

    finally:
        cursor.close()
        conn.close()

    return render_template(
        'dashboard.html',
        total=total,
        status_data=status_data,
        severity_data=severity_data,
        avg_hours=avg_hours,
        recurring_bugs=recurring_bugs,
        performance=performance,
        monthly_trends=monthly_trends
    )

@app.route('/update_status', methods=['POST'])
@login_required
def update_status():

    # Only Admin and Developer can update bugs
    if current_user.role not in ['Admin', 'Developer']:
        abort(403)

    bug_id = request.form['bug_id']
    status = request.form['status']
    print("FORM DATA:", request.form)
    print("BUG ID:", bug_id)
    print("STATUS:", status)

    allowed_statuses = ['Open', 'In Progress', 'Resolved']

    if status not in allowed_statuses:
        abort(400)

    conn = get_connection()
    cursor = conn.cursor()

    try:
        query = """
            UPDATE bugs
            SET status = %s,
                resolved_at = CASE
                    WHEN %s = 'Resolved' THEN NOW()
                    ELSE NULL
                END
            WHERE bug_id = %s
        """

        cursor.execute(query, (status, status, bug_id))
        conn.commit()
        cursor.execute(
    "SELECT status FROM bugs WHERE bug_id = %s",
    (bug_id,)
)

        updated_status = cursor.fetchone()

        print("DATABASE STATUS:", updated_status)
        print("Bug ID:", bug_id)
        print("Selected Status:", status)
        print("Rows Updated:", cursor.rowcount)

    finally:
        cursor.close()
        conn.close()

    return redirect('/bugs')
@app.route('/export_bugs')
@login_required
def export_bugs():

    if current_user.role != 'Admin':
        abort(403)

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT bug_id, title, description, severity,
                   status, reported_by, created_at,
                   estimated_resolution_hours, resolved_at
            FROM bugs
            ORDER BY created_at DESC
        """)

        bugs = cursor.fetchall()

    finally:
        cursor.close()
        conn.close()

    response = make_response()

    response.headers['Content-Type'] = 'text/csv'
    response.headers['Content-Disposition'] = (
        'attachment; filename=BugTrace_Reports.csv'
    )

    writer = csv.writer(response.response)

    writer.writerow([
        'Bug ID', 'Title', 'Description', 'Severity',
        'Status', 'Reported By', 'Created At',
        'Estimated Hours', 'Resolved At'
    ])

    for bug in bugs:
        writer.writerow([
            bug['bug_id'],
            bug['title'],
            bug['description'],
            bug['severity'],
            bug['status'],
            bug['reported_by'],
            bug['created_at'],
            bug['estimated_resolution_hours'],
            bug['resolved_at']
        ])

    response.response = [response.get_data()]
    response.headers['Content-Length'] = len(response.get_data())

    return response
@app.route('/bug/<int:bug_id>')
@login_required
def bug_details(bug_id):

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT *,
                CASE
                    WHEN status = 'Resolved'
                    AND resolved_at IS NOT NULL
                    THEN ROUND(
                        TIMESTAMPDIFF(
                            SECOND, created_at, resolved_at
                        ) / 3600, 2
                    )
                    ELSE NULL
                END AS actual_resolution_hours
            FROM bugs
            WHERE bug_id = %s
        """, (bug_id,))

        bug = cursor.fetchone()

    finally:
        cursor.close()
        conn.close()

    if not bug:
        abort(404)

    return render_template('bug_details.html', bug=bug)
# RUN APPLICATION
if __name__ == '__main__':
    app.run(debug=True)
    