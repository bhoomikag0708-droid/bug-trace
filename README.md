# BugTrace

An intelligent bug tracking and analysis system built with Python, Flask, and MySQL to log defects, track resolution status, and detect duplicate bug reports using text similarity.

## Features
- User authentication (`auth.py`)
- Bug logging, tracking, and status updates
- Duplicate bug detection via text similarity
- Analytics dashboard and issue history

## Tech Stack
- **Backend:** Python, Flask
- **Database:** MySQL
- **Frontend:** HTML, CSS
- **ML:** Scikit-learn

## Run Locally
```bash
git clone [https://github.com/bhoomikag0708-droid/bug-trace.git](https://github.com/bhoomikag0708-droid/bug-trace.git)
cd bug-trace
python -m venv .venv
.venv\Scripts\activate
pip install -r requirement.txt
python app.py
