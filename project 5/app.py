import math
import os
import re
import sqlite3
from datetime import date, timedelta

from flask import Flask, flash, g, redirect, render_template, request, url_for

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "db.sqlite")
PER_PAGE = 5
LOAN_DAYS = 14        # standard borrowing period
FINE_PER_DAY = 5      # rupees per overdue day

CATEGORIES = ["Computer Science", "Science", "Mathematics", "Commerce",
              "History", "Biography", "Literature", "Fiction"]
DEPARTMENTS = ["BCA", "BBA", "BCom", "BSc", "BA", "MCA"]
SEMESTERS = [f"Semester {n}" for n in range(1, 9)]
BOOK_STATUSES = ["Available", "Out of Stock"]
ISSUE_FILTERS = ["Pending", "Overdue", "Returned"]
SECTIONS = ["books", "students", "issues"]

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^[6-9][0-9]{9}$")
ISBN_RE = re.compile(r"^(\d{13}|\d{9}[\dX])$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

app = Flask(__name__)
app.secret_key = "change-this-secret-key"  # needed for flash messages

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL CHECK (length(title) BETWEEN 2 AND 150),
    author TEXT NOT NULL CHECK (length(author) BETWEEN 2 AND 100),
    publisher TEXT NOT NULL CHECK (length(publisher) BETWEEN 2 AND 100),
    isbn TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL,
    pub_year INTEGER NOT NULL,
    total_qty INTEGER NOT NULL CHECK (total_qty >= 1),
    available_qty INTEGER NOT NULL CHECK (available_qty >= 0),
    price REAL NOT NULL CHECK (price > 0),
    status TEXT NOT NULL DEFAULT 'Available',
    CHECK (available_qty <= total_qty)
);

CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL CHECK (length(name) BETWEEN 2 AND 100),
    phone TEXT NOT NULL CHECK (length(phone) = 10),
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    department TEXT NOT NULL,
    class_sem TEXT NOT NULL,
    address TEXT NOT NULL,
    reg_date TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    book_id INTEGER NOT NULL,
    student_name TEXT NOT NULL,
    book_title TEXT NOT NULL,
    issue_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    return_date TEXT,
    status TEXT NOT NULL DEFAULT 'Issued',
    fine REAL NOT NULL DEFAULT 0
);
"""


# ---------------------------------------------------------------- database
def get_db():
    """Open one connection per request."""
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def seed_db(conn):
    """Insert sample books, students and issue records (only on a brand new database)."""
    today = date.today()

    # title, author, publisher, isbn, category, year, quantity, price
    books = [
        ("Python Crash Course", "Eric Matthes", "No Starch Press", "9781593279288", "Computer Science", 2019, 4, 599),
        ("Let Us C", "Yashavant Kanetkar", "BPB Publications", "9788183331630", "Computer Science", 2020, 5, 399),
        ("Database System Concepts", "Abraham Silberschatz", "McGraw Hill", "9780078022159", "Computer Science", 2019, 3, 899),
        ("Wings of Fire", "A. P. J. Abdul Kalam", "Universities Press", "9788173711466", "Biography", 1999, 4, 250),
        ("The Discovery of India", "Jawaharlal Nehru", "Penguin India", "9780143031031", "History", 2004, 3, 350),
        ("A Brief History of Time", "Stephen Hawking", "Bantam Books", "9780553380163", "Science", 1998, 1, 499),
        ("Higher Engineering Mathematics", "B. S. Grewal", "Khanna Publishers", "9788174091956", "Mathematics", 2017, 4, 650),
        ("Financial Accounting", "S. N. Maheshwari", "Vikas Publishing", "9788125953326", "Commerce", 2018, 3, 520),
        ("Godan", "Munshi Premchand", "Rajpal and Sons", "9788170283614", "Literature", 2012, 2, 180),
        ("Yayati", "V. S. Khandekar", "Continental Prakashan", "9788174350001", "Literature", 2010, 2, 300),
    ]
    # name, phone, email, department, semester, address, registration offset (days)
    students = [
        ("Aarav Patil", "9876543210", "aarav.patil@example.com", "BCA", "Semester 3", "12, Shivaji Nagar, Pune", -200),
        ("Sneha Kulkarni", "9823456781", "sneha.kulkarni@example.com", "BCA", "Semester 5", "45, Kothrud, Pune", -190),
        ("Rohan Deshmukh", "9765432109", "rohan.deshmukh@example.com", "BCom", "Semester 1", "7, Gandhi Road, Kolhapur", -180),
        ("Pooja Jadhav", "9890123456", "pooja.jadhav@example.com", "BSc", "Semester 4", "21, MG Road, Satara", -170),
        ("Omkar Shinde", "9712345678", "omkar.shinde@example.com", "BBA", "Semester 2", "3, Station Road, Sangli", -160),
        ("Priya Joshi", "9922334455", "priya.joshi@example.com", "MCA", "Semester 1", "88, Deccan, Pune", -150),
        ("Vikram More", "8888776655", "vikram.more@example.com", "BA", "Semester 6", "15, Tilak Road, Nashik", -140),
        ("Neha Pawar", "7066554433", "neha.pawar@example.com", "BCA", "Semester 3", "29, Camp Area, Pune", -130),
    ]
    # student no., book no., issue offset (days), days kept (None = still issued)
    loans = [
        (1, 1, -130, 10), (2, 3, -120, 18), (3, 2, -100, 12), (4, 5, -95, 20),
        (5, 4, -80, 14), (6, 7, -70, 25), (7, 8, -60, 9), (8, 9, -55, 16),
        (1, 10, -40, 13), (2, 2, -35, 30), (3, 1, -30, 10), (4, 3, -25, 11),
        (5, 2, -5, None), (6, 4, -3, None), (7, 5, -20, None),
        (8, 6, -30, None), (1, 7, -18, None), (2, 8, -2, None),
    ]

    book_ids, student_ids = [], []
    for b in books:
        cur = conn.execute(
            "INSERT INTO books (title, author, publisher, isbn, category, pub_year, "
            "total_qty, available_qty, price) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (b[0], b[1], b[2], b[3], b[4], b[5], b[6], b[6], b[7]),
        )
        book_ids.append(cur.lastrowid)
    for s in students:
        cur = conn.execute(
            "INSERT INTO students (name, phone, email, department, class_sem, address, reg_date) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (s[0], s[1], s[2], s[3], s[4], s[5], (today + timedelta(days=s[6])).isoformat()),
        )
        student_ids.append(cur.lastrowid)

    for s_no, b_no, offset, kept in loans:
        issue = today + timedelta(days=offset)
        due = issue + timedelta(days=LOAN_DAYS)
        if kept is None:
            ret, status, fine = None, "Issued", 0
        else:
            ret = issue + timedelta(days=kept)
            status = "Returned"
            fine = max(0, (ret - due).days) * FINE_PER_DAY
        conn.execute(
            "INSERT INTO issues (student_id, book_id, student_name, book_title, issue_date, "
            "due_date, return_date, status, fine) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (student_ids[s_no - 1], book_ids[b_no - 1], students[s_no - 1][0],
             books[b_no - 1][0], issue.isoformat(), due.isoformat(),
             ret.isoformat() if ret else None, status, fine),
        )

    # Recalculate stock from the active issues
    conn.execute(
        "UPDATE books SET available_qty = total_qty - "
        "(SELECT COUNT(*) FROM issues WHERE issues.book_id = books.id AND issues.status = 'Issued')"
    )
    conn.execute(
        "UPDATE books SET status = CASE WHEN available_qty > 0 THEN 'Available' ELSE 'Out of Stock' END"
    )


def init_db():
    """Create the tables if they do not exist. A brand new database gets sample data."""
    fresh = not os.path.exists(DB_PATH)
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    if fresh:
        seed_db(conn)
    conn.commit()
    conn.close()


# --------------------------------------------------------------- helpers
def clean(text):
    """Trim and collapse repeated spaces."""
    return " ".join((text or "").split())


def valid_name(text):
    return all(ch.isalpha() or ch in " .'-" for ch in text)


def parse_date(text):
    """Return a date for 'YYYY-MM-DD', otherwise None."""
    if not DATE_RE.match(text or ""):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def to_int(text):
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def like_pattern(text):
    """Escape LIKE wildcards so '%' and '_' are searched literally."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def list_state():
    """Current section, search, filters and page (from the URL or hidden form fields)."""
    section = request.values.get("section", "books")
    if section not in SECTIONS:
        section = "books"
    allowed = {"books": CATEGORIES, "students": DEPARTMENTS, "issues": ISSUE_FILTERS}[section]
    f = request.values.get("f", "").strip()
    s = request.values.get("s", "").strip()
    return {
        "section": section,
        "q": request.values.get("q", "").strip()[:100],
        "f": f if f in allowed else "",
        "s": s if section == "books" and s in BOOK_STATUSES else "",
        "page": max(1, request.values.get("page", 1, type=int) or 1),
    }


def list_url(st, **changes):
    params = {**st, **changes}
    params = {k: v for k, v in params.items() if v not in ("", None)}
    return url_for("index", **params)


def back_to_list(**changes):
    """Redirect to the list the user was on (same section, search, filter, page)."""
    return redirect(list_url(list_state(), **changes))


def decorate_issue(row, today):
    """Add overdue days, current fine and display state to an issue row."""
    d = dict(row)
    due = date.fromisoformat(d["due_date"])
    if d["status"] == "Returned":
        ret = date.fromisoformat(d["return_date"])
        d["state"] = "Returned"
        d["overdue_days"] = max(0, (ret - due).days)
        d["current_fine"] = d["fine"]
    else:
        days = max(0, (today - due).days)
        d["state"] = "Overdue" if days else "Pending"
        d["overdue_days"] = days
        d["current_fine"] = days * FINE_PER_DAY
    return d


# -------------------------------------------------------------- validation
def validate_book(form, db, book_id=None):
    data = {
        "title": clean(form.get("title")),
        "author": clean(form.get("author")),
        "publisher": clean(form.get("publisher")),
        "isbn": re.sub(r"[\s\-]", "", form.get("isbn", "")).upper(),
        "category": form.get("category", "").strip(),
        "pub_year": form.get("pub_year", "").strip(),
        "total_qty": form.get("total_qty", "").strip(),
        "price": form.get("price", "").strip(),
    }
    errors = {}

    if not 2 <= len(data["title"]) <= 150:
        errors["title"] = "Title must be 2 to 150 characters."

    if not 2 <= len(data["author"]) <= 100:
        errors["author"] = "Author name must be 2 to 100 characters."
    elif not valid_name(data["author"]):
        errors["author"] = "Author name may contain only letters, spaces, . ' and -"

    if not 2 <= len(data["publisher"]) <= 100:
        errors["publisher"] = "Publisher must be 2 to 100 characters."

    if not ISBN_RE.match(data["isbn"]):
        errors["isbn"] = "ISBN must be 10 or 13 digits (ISBN-10 may end with X)."
    elif db.execute("SELECT 1 FROM books WHERE isbn = ? AND id != ?",
                    (data["isbn"], book_id or 0)).fetchone():
        errors["isbn"] = "A book with this ISBN already exists."

    if data["category"] not in CATEGORIES:
        errors["category"] = "Select a valid category."

    this_year = date.today().year
    year = to_int(data["pub_year"])
    if year is None or not 1800 <= year <= this_year:
        errors["pub_year"] = f"Enter a year between 1800 and {this_year}."
    else:
        data["pub_year"] = year

    issued = 0
    if book_id:
        issued = db.execute(
            "SELECT COUNT(*) FROM issues WHERE book_id = ? AND status = 'Issued'", (book_id,)
        ).fetchone()[0]
    qty = to_int(data["total_qty"])
    if qty is None or not 1 <= qty <= 1000:
        errors["total_qty"] = "Quantity must be a whole number from 1 to 1000."
    elif qty < issued:
        errors["total_qty"] = f"{issued} copies are currently issued, so quantity cannot be lower."
    else:
        data["total_qty"] = qty
        data["available_qty"] = qty - issued

    try:
        price = float(data["price"])
        if not math.isfinite(price) or not 0 < price <= 100000:
            raise ValueError
        data["price"] = round(price, 2)
    except ValueError:
        errors["price"] = "Price must be a number greater than 0 (maximum 100000)."

    return data, errors


def validate_student(form, db, student_id=None):
    data = {
        "name": clean(form.get("name")),
        "phone": form.get("phone", "").strip(),
        "email": form.get("email", "").strip().lower(),
        "department": form.get("department", "").strip(),
        "class_sem": form.get("class_sem", "").strip(),
        "address": clean(form.get("address")),
        "reg_date": form.get("reg_date", "").strip(),
    }
    errors = {}

    if not 2 <= len(data["name"]) <= 100:
        errors["name"] = "Name must be 2 to 100 characters."
    elif not valid_name(data["name"]):
        errors["name"] = "Name may contain only letters, spaces, . ' and -"

    # 10-digit Indian mobile number (optional +91, spaces and dashes allowed)
    phone = re.sub(r"[\s\-]", "", data["phone"])
    if phone.startswith("+91"):
        phone = phone[3:]
    if not PHONE_RE.match(phone):
        errors["phone"] = "Enter a valid 10-digit mobile number starting with 6-9."
    else:
        data["phone"] = phone

    if len(data["email"]) > 120 or not EMAIL_RE.match(data["email"]):
        errors["email"] = "Enter a valid email address."
    elif db.execute("SELECT 1 FROM students WHERE email = ? AND id != ?",
                    (data["email"], student_id or 0)).fetchone():
        errors["email"] = "A student with this email already exists."

    if data["department"] not in DEPARTMENTS:
        errors["department"] = "Select a valid department."
    if data["class_sem"] not in SEMESTERS:
        errors["class_sem"] = "Select a valid class / semester."
    if not 5 <= len(data["address"]) <= 200:
        errors["address"] = "Address must be 5 to 200 characters."

    reg = parse_date(data["reg_date"])
    if reg is None:
        errors["reg_date"] = "Enter a valid registration date."
    elif reg > date.today():
        errors["reg_date"] = "Registration date cannot be in the future."

    return data, errors


def validate_issue(form, db):
    data = {
        "student_id": form.get("student_id", "").strip(),
        "book_id": form.get("book_id", "").strip(),
        "issue_date": form.get("issue_date", "").strip(),
        "due_date": form.get("due_date", "").strip(),
    }
    errors = {}
    today = date.today()

    student = book = None
    sid, bid = to_int(data["student_id"]), to_int(data["book_id"])
    if sid:
        student = db.execute("SELECT * FROM students WHERE id = ?", (sid,)).fetchone()
    if bid:
        book = db.execute("SELECT * FROM books WHERE id = ?", (bid,)).fetchone()

    if student is None:
        errors["student_id"] = "Select a valid student."
    if book is None:
        errors["book_id"] = "Select a valid book."
    elif book["available_qty"] < 1:
        errors["book_id"] = "No copies of this book are available."

    issue_date = parse_date(data["issue_date"])
    if issue_date is None:
        errors["issue_date"] = "Enter a valid issue date."
    elif issue_date > today:
        errors["issue_date"] = "Issue date cannot be in the future."

    due_date = parse_date(data["due_date"]) if data["due_date"] else None
    if data["due_date"] and due_date is None:
        errors["due_date"] = "Enter a valid due date."
    elif issue_date and "issue_date" not in errors:
        if due_date is None:                       # blank = standard 14 days
            due_date = issue_date + timedelta(days=LOAN_DAYS)
        elif due_date <= issue_date:
            errors["due_date"] = "Due date must be after the issue date."
        elif (due_date - issue_date).days > LOAN_DAYS:
            errors["due_date"] = f"Due date cannot be more than {LOAN_DAYS} days after the issue date."

    if student and book and "book_id" not in errors:
        if db.execute("SELECT 1 FROM issues WHERE student_id = ? AND book_id = ? AND status = 'Issued'",
                      (sid, bid)).fetchone():
            errors["book_id"] = "This student already has this book issued."

    if not errors:
        data.update({
            "student_id": sid, "book_id": bid,
            "student_name": student["name"], "book_title": book["title"],
            "issue_date": issue_date.isoformat(), "due_date": due_date.isoformat(),
        })
    return data, errors


# --------------------------------------------------------- list + search
def build_list(db, st, today):
    """Search, filter and paginate the table of the current section."""
    section, q, f = st["section"], st["q"], st["f"]
    where, params = [], []

    if section == "books":
        table = "books"
        search_cols = ["title", "author", "publisher", "isbn", "category"]
        id_cols = ["id"]
        if f:
            where.append("category = ?")
            params.append(f)
        if st["s"]:
            where.append("status = ?")
            params.append(st["s"])
    elif section == "students":
        table = "students"
        search_cols = ["name", "email", "phone", "department"]
        id_cols = ["id"]
        if f:
            where.append("department = ?")
            params.append(f)
    else:
        table = "issues"
        search_cols = ["student_name", "book_title"]
        id_cols = ["id", "student_id", "book_id"]
        if f == "Pending":
            where.append("status = 'Issued' AND due_date >= ?")
            params.append(today.isoformat())
        elif f == "Overdue":
            where.append("status = 'Issued' AND due_date < ?")
            params.append(today.isoformat())
        elif f == "Returned":
            where.append("status = 'Returned'")

    if q:
        clauses = [f"{c} LIKE ? ESCAPE '\\'" for c in search_cols]
        q_params = [like_pattern(q)] * len(search_cols)
        m = re.fullmatch(r"[A-Za-z]?0*(\d+)", q)      # IDs such as 7, B007, S003
        if m:
            clauses += [f"{c} = ?" for c in id_cols]
            q_params += [int(m.group(1))] * len(id_cols)
        where.append("(" + " OR ".join(clauses) + ")")
        params += q_params

    where_sql = "WHERE " + " AND ".join(where) if where else ""
    total = db.execute(f"SELECT COUNT(*) FROM {table} {where_sql}", params).fetchone()[0]
    pages = max(1, math.ceil(total / PER_PAGE))
    page = max(1, min(st["page"], pages))
    rows = db.execute(
        f"SELECT * FROM {table} {where_sql} ORDER BY id DESC LIMIT ? OFFSET ?",
        params + [PER_PAGE, (page - 1) * PER_PAGE],
    ).fetchall()

    if section == "issues":
        rows = [decorate_issue(r, today) for r in rows]
    return rows, total, pages, page


def render_index(edit_id=None, form_data=None, errors=None):
    st = list_state()
    db = get_db()
    today = date.today()

    rows, total, pages, page = build_list(db, st, today)
    st["page"] = page

    # Edit mode opened from the Edit button: /?section=books&edit=<id>
    if form_data is None and st["section"] in ("books", "students"):
        edit_param = request.args.get("edit", type=int)
        if edit_param:
            row = db.execute(f"SELECT * FROM {st['section']} WHERE id = ?", (edit_param,)).fetchone()
            if row:
                edit_id, form_data = edit_param, dict(row)
            else:
                flash("Record not found.", "danger")

    filter_options = {"books": CATEGORIES, "students": DEPARTMENTS,
                      "issues": ISSUE_FILTERS}[st["section"]]
    filter_label = {"books": "All categories", "students": "All departments",
                    "issues": "All records"}[st["section"]]
    search_hint = {"books": "Search title, author, ISBN, category or book ID",
                   "students": "Search name, email, phone or student ID",
                   "issues": "Search student, book or ID"}[st["section"]]

    issue_students, issue_books = [], []
    if st["section"] == "issues":
        issue_students = db.execute("SELECT id, name, department FROM students ORDER BY name").fetchall()
        issue_books = db.execute(
            "SELECT id, title, available_qty FROM books WHERE available_qty > 0 ORDER BY title"
        ).fetchall()

    return render_template(
        "index.html",
        st=st,
        link=lambda **changes: list_url(st, **changes),
        rows=rows, total=total, pages=pages, page=page,
        edit_id=edit_id, form_data=form_data or {}, errors=errors or {},
        categories=CATEGORIES, departments=DEPARTMENTS, semesters=SEMESTERS,
        book_statuses=BOOK_STATUSES,
        filter_options=filter_options, filter_label=filter_label, search_hint=search_hint,
        issue_students=issue_students, issue_books=issue_books,
        today=today.isoformat(), loan_days=LOAN_DAYS, fine_per_day=FINE_PER_DAY,
    )


# ------------------------------------------------------------------ routes
@app.route("/")
def index():
    return render_index()


# ---- books
@app.route("/books/add", methods=["POST"])
def add_book():
    db = get_db()
    data, errors = validate_book(request.form, db)
    if not errors:
        try:
            db.execute(
                "INSERT INTO books (title, author, publisher, isbn, category, pub_year, "
                "total_qty, available_qty, price, status) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Available')",
                (data["title"], data["author"], data["publisher"], data["isbn"],
                 data["category"], data["pub_year"], data["total_qty"],
                 data["available_qty"], data["price"]),
            )
            db.commit()
            flash("Book added successfully.", "success")
            return back_to_list(page=1)
        except sqlite3.IntegrityError:
            db.rollback()
            errors["isbn"] = "A book with this ISBN already exists."
        except sqlite3.Error:
            db.rollback()
            flash("Database error. Please try again.", "danger")
    return render_index(form_data=data, errors=errors)


@app.route("/books/edit/<int:book_id>", methods=["POST"])
def edit_book(book_id):
    db = get_db()
    if db.execute("SELECT 1 FROM books WHERE id = ?", (book_id,)).fetchone() is None:
        flash("Book not found.", "danger")
        return back_to_list()

    data, errors = validate_book(request.form, db, book_id)
    if not errors:
        try:
            status = "Available" if data["available_qty"] > 0 else "Out of Stock"
            db.execute(
                "UPDATE books SET title = ?, author = ?, publisher = ?, isbn = ?, category = ?, "
                "pub_year = ?, total_qty = ?, available_qty = ?, price = ?, status = ? WHERE id = ?",
                (data["title"], data["author"], data["publisher"], data["isbn"],
                 data["category"], data["pub_year"], data["total_qty"],
                 data["available_qty"], data["price"], status, book_id),
            )
            db.execute("UPDATE issues SET book_title = ? WHERE book_id = ?",
                       (data["title"], book_id))
            db.commit()
            flash("Book updated successfully.", "success")
            return back_to_list()
        except sqlite3.IntegrityError:
            db.rollback()
            errors["isbn"] = "A book with this ISBN already exists."
        except sqlite3.Error:
            db.rollback()
            flash("Database error. Please try again.", "danger")
    return render_index(edit_id=book_id, form_data=data, errors=errors)


@app.route("/books/delete/<int:book_id>", methods=["POST"])
def delete_book(book_id):
    db = get_db()
    issued = db.execute(
        "SELECT COUNT(*) FROM issues WHERE book_id = ? AND status = 'Issued'", (book_id,)
    ).fetchone()[0]
    if issued:
        flash(f"Cannot delete: {issued} copy/copies of this book are currently issued.", "danger")
    else:
        try:
            cur = db.execute("DELETE FROM books WHERE id = ?", (book_id,))
            db.commit()
            if cur.rowcount:
                flash("Book deleted.", "success")
            else:
                flash("Book not found.", "danger")
        except sqlite3.Error:
            db.rollback()
            flash("Database error. Please try again.", "danger")
    return back_to_list()


# ---- students
@app.route("/students/add", methods=["POST"])
def add_student():
    db = get_db()
    data, errors = validate_student(request.form, db)
    if not errors:
        try:
            db.execute(
                "INSERT INTO students (name, phone, email, department, class_sem, address, reg_date) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (data["name"], data["phone"], data["email"], data["department"],
                 data["class_sem"], data["address"], data["reg_date"]),
            )
            db.commit()
            flash("Student added successfully.", "success")
            return back_to_list(page=1)
        except sqlite3.IntegrityError:
            db.rollback()
            errors["email"] = "A student with this email already exists."
        except sqlite3.Error:
            db.rollback()
            flash("Database error. Please try again.", "danger")
    return render_index(form_data=data, errors=errors)


@app.route("/students/edit/<int:student_id>", methods=["POST"])
def edit_student(student_id):
    db = get_db()
    if db.execute("SELECT 1 FROM students WHERE id = ?", (student_id,)).fetchone() is None:
        flash("Student not found.", "danger")
        return back_to_list()

    data, errors = validate_student(request.form, db, student_id)
    if not errors:
        try:
            db.execute(
                "UPDATE students SET name = ?, phone = ?, email = ?, department = ?, "
                "class_sem = ?, address = ?, reg_date = ? WHERE id = ?",
                (data["name"], data["phone"], data["email"], data["department"],
                 data["class_sem"], data["address"], data["reg_date"], student_id),
            )
            db.execute("UPDATE issues SET student_name = ? WHERE student_id = ?",
                       (data["name"], student_id))
            db.commit()
            flash("Student updated successfully.", "success")
            return back_to_list()
        except sqlite3.IntegrityError:
            db.rollback()
            errors["email"] = "A student with this email already exists."
        except sqlite3.Error:
            db.rollback()
            flash("Database error. Please try again.", "danger")
    return render_index(edit_id=student_id, form_data=data, errors=errors)


@app.route("/students/delete/<int:student_id>", methods=["POST"])
def delete_student(student_id):
    db = get_db()
    issued = db.execute(
        "SELECT COUNT(*) FROM issues WHERE student_id = ? AND status = 'Issued'", (student_id,)
    ).fetchone()[0]
    if issued:
        flash(f"Cannot delete: this student still has {issued} book(s) to return.", "danger")
    else:
        try:
            cur = db.execute("DELETE FROM students WHERE id = ?", (student_id,))
            db.commit()
            if cur.rowcount:
                flash("Student deleted.", "success")
            else:
                flash("Student not found.", "danger")
        except sqlite3.Error:
            db.rollback()
            flash("Database error. Please try again.", "danger")
    return back_to_list()


# ---- issue and return (both use a database transaction)
@app.route("/issue", methods=["POST"])
def issue_book():
    db = get_db()
    data, errors = validate_issue(request.form, db)
    if not errors:
        try:
            # Step 1: reduce stock. The "available_qty > 0" check makes this safe
            # even if two librarians issue the last copy at the same moment.
            cur = db.execute(
                "UPDATE books SET available_qty = available_qty - 1, "
                "status = CASE WHEN available_qty - 1 > 0 THEN 'Available' ELSE 'Out of Stock' END "
                "WHERE id = ? AND available_qty > 0",
                (data["book_id"],),
            )
            if cur.rowcount == 0:
                db.rollback()
                errors["book_id"] = "No copies of this book are available."
            else:
                # Step 2: create the issue record, then commit both changes together
                db.execute(
                    "INSERT INTO issues (student_id, book_id, student_name, book_title, "
                    "issue_date, due_date, status, fine) VALUES (?, ?, ?, ?, ?, ?, 'Issued', 0)",
                    (data["student_id"], data["book_id"], data["student_name"],
                     data["book_title"], data["issue_date"], data["due_date"]),
                )
                db.commit()
                flash(f"Book issued to {data['student_name']}. Due date: {data['due_date']}.", "success")
                return back_to_list(page=1)
        except sqlite3.Error:
            db.rollback()
            flash("Database error. The book was not issued.", "danger")
    return render_index(form_data=data, errors=errors)


@app.route("/return/<int:issue_id>", methods=["POST"])
def return_book(issue_id):
    db = get_db()
    issue = db.execute("SELECT * FROM issues WHERE id = ?", (issue_id,)).fetchone()
    if issue is None or issue["status"] != "Issued":
        flash("Issue record not found or the book is already returned.", "danger")
        return back_to_list()

    return_date = parse_date(request.form.get("return_date", ""))
    issue_date = date.fromisoformat(issue["issue_date"])
    due_date = date.fromisoformat(issue["due_date"])

    if return_date is None:
        flash("Enter a valid return date.", "danger")
    elif return_date < issue_date:
        flash("Return date cannot be before the issue date.", "danger")
    elif return_date > date.today():
        flash("Return date cannot be in the future.", "danger")
    else:
        fine = max(0, (return_date - due_date).days) * FINE_PER_DAY
        try:
            cur = db.execute(
                "UPDATE issues SET return_date = ?, status = 'Returned', fine = ? "
                "WHERE id = ? AND status = 'Issued'",
                (return_date.isoformat(), fine, issue_id),
            )
            if cur.rowcount == 1:
                db.execute(
                    "UPDATE books SET available_qty = available_qty + 1, status = 'Available' "
                    "WHERE id = ?",
                    (issue["book_id"],),
                )
                db.commit()
                if fine:
                    flash(f"Book returned. Late fine: Rs. {fine:,.0f}.", "warning")
                else:
                    flash("Book returned on time. No fine.", "success")
            else:
                db.rollback()
                flash("This book was already returned.", "danger")
        except sqlite3.Error:
            db.rollback()
            flash("Database error. The return was not saved.", "danger")
    return back_to_list()


# --------------------------------------------------------------- dashboard
@app.route("/dashboard")
def dashboard():
    db = get_db()
    today = date.today().isoformat()

    titles, copies, available = db.execute(
        "SELECT COUNT(*), COALESCE(SUM(total_qty), 0), COALESCE(SUM(available_qty), 0) FROM books"
    ).fetchone()
    students = db.execute("SELECT COUNT(*) FROM students").fetchone()[0]
    issued_now = db.execute("SELECT COUNT(*) FROM issues WHERE status = 'Issued'").fetchone()[0]
    returned = db.execute("SELECT COUNT(*) FROM issues WHERE status = 'Returned'").fetchone()[0]
    overdue = db.execute(
        "SELECT COUNT(*) FROM issues WHERE status = 'Issued' AND due_date < ?", (today,)
    ).fetchone()[0]
    fine_collected = db.execute(
        "SELECT COALESCE(SUM(fine), 0) FROM issues WHERE status = 'Returned'"
    ).fetchone()[0]
    overdue_days = db.execute(
        "SELECT COALESCE(SUM(CAST(julianday(?) - julianday(due_date) AS INTEGER)), 0) "
        "FROM issues WHERE status = 'Issued' AND due_date < ?", (today, today)
    ).fetchone()[0]

    stats = {
        "titles": titles, "copies": copies, "available": available,
        "students": students, "issued": issued_now, "returned": returned,
        "overdue": overdue, "fine_collected": fine_collected,
        "fine_pending": overdue_days * FINE_PER_DAY,
    }

    category_rows = db.execute(
        "SELECT category, COUNT(*) AS c FROM books GROUP BY category ORDER BY category"
    ).fetchall()
    issue_rows = db.execute(
        "SELECT substr(issue_date, 1, 7) AS m, COUNT(*) AS c FROM issues GROUP BY m"
    ).fetchall()
    return_rows = db.execute(
        "SELECT substr(return_date, 1, 7) AS m, COUNT(*) AS c FROM issues "
        "WHERE return_date IS NOT NULL GROUP BY m"
    ).fetchall()

    issues_by_month = {r["m"]: r["c"] for r in issue_rows}
    returns_by_month = {r["m"]: r["c"] for r in return_rows}
    months = sorted(set(issues_by_month) | set(returns_by_month))

    chart_data = {
        "category_labels": [r["category"] for r in category_rows],
        "category_counts": [r["c"] for r in category_rows],
        "month_labels": months,
        "issue_counts": [issues_by_month.get(m, 0) for m in months],
        "return_counts": [returns_by_month.get(m, 0) for m in months],
        "availability_labels": ["Available copies", "Issued copies"],
        "availability_counts": [available, issued_now],
    }
    return render_template("dashboard.html", stats=stats, chart_data=chart_data)


init_db()

if __name__ == "__main__":
    app.run(debug=True)