import os
import re
import socket
import threading
import webbrowser
from html import escape
from datetime import datetime
from math import ceil
from functools import wraps
from io import BytesIO
from zoneinfo import ZoneInfo

import pymysql
from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash,
    send_file,
)
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, A4
from reportlab.platypus import (
    SimpleDocTemplate,
    Table,
    TableStyle,
    Paragraph,
    Spacer,
)
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from werkzeug.security import check_password_hash


app = Flask(__name__)

app.secret_key = os.getenv(
    "WEB_SECRET_KEY",
    "replace-with-long-random-secret"
)

TZ = ZoneInfo("Africa/Addis_Ababa")


# ============================================================
# PDF FONTS
# ============================================================

PDF_FONT_PATH = (
    "/usr/share/fonts/truetype/noto/"
    "NotoSansEthiopic-Regular.ttf"
)

PDF_FONT_BOLD_PATH = (
    "/usr/share/fonts/truetype/noto/"
    "NotoSansEthiopic-Bold.ttf"
)

PDF_LATIN_PATH = (
    "/usr/share/fonts/truetype/dejavu/"
    "DejaVuSans.ttf"
)

PDF_LATIN_BOLD_PATH = (
    "/usr/share/fonts/truetype/dejavu/"
    "DejaVuSans-Bold.ttf"
)

PDF_FONT = "NotoEthiopic"
PDF_FONT_BOLD = "NotoEthiopic-Bold"
PDF_LATIN = "DejaVuSans"
PDF_LATIN_BOLD = "DejaVuSans-Bold"


if os.path.exists(PDF_FONT_PATH):

    pdfmetrics.registerFont(
        TTFont(PDF_FONT, PDF_FONT_PATH)
    )

    if os.path.exists(PDF_FONT_BOLD_PATH):
        pdfmetrics.registerFont(
            TTFont(
                PDF_FONT_BOLD,
                PDF_FONT_BOLD_PATH
            )
        )
    else:
        pdfmetrics.registerFont(
            TTFont(
                PDF_FONT_BOLD,
                PDF_FONT_PATH
            )
        )

else:
    PDF_FONT = "Helvetica"
    PDF_FONT_BOLD = "Helvetica-Bold"


if os.path.exists(PDF_LATIN_PATH):

    pdfmetrics.registerFont(
        TTFont(PDF_LATIN, PDF_LATIN_PATH)
    )

    if os.path.exists(PDF_LATIN_BOLD_PATH):
        pdfmetrics.registerFont(
            TTFont(
                PDF_LATIN_BOLD,
                PDF_LATIN_BOLD_PATH
            )
        )
    else:
        pdfmetrics.registerFont(
            TTFont(
                PDF_LATIN_BOLD,
                PDF_LATIN_PATH
            )
        )

else:
    PDF_LATIN = "Helvetica"
    PDF_LATIN_BOLD = "Helvetica-Bold"


def pdf_cell(value, bold=False):

    text = escape(str(value or ""))

    parts = re.split(
        r"([\u1200-\u137f]+)",
        text
    )

    latin_font = (
        PDF_LATIN_BOLD
        if bold
        else PDF_LATIN
    )

    ethiopic_font = (
        PDF_FONT_BOLD
        if bold
        else PDF_FONT
    )

    markup = "".join(
        f'<font name="'
        f'{ethiopic_font if index % 2 else latin_font}'
        f'">{part}</font>'
        for index, part in enumerate(parts)
        if part
    )

    style = getSampleStyleSheet()["Normal"]

    style.fontName = latin_font
    style.fontSize = 7
    style.leading = 8

    return Paragraph(markup, style)


# ============================================================
# DATABASE
# ============================================================

DB_CONFIG = {
    "host": os.getenv(
        "MYSQL_HOST",
        os.getenv("DB_HOST", "localhost")
    ),

    "port": int(
        os.getenv(
            "MYSQL_PORT",
            os.getenv("DB_PORT", "3306")
        )
    ),

    "user": os.getenv(
        "MYSQL_USER",
        os.getenv("DB_USER", "root")
    ),

    "password": os.getenv(
        "MYSQL_PASSWORD",
        os.getenv("DB_PASSWORD", "pass@1234")
    ),

    "database": os.getenv(
        "MYSQL_DATABASE",
        os.getenv("DB_NAME", "transport")
    ),

    "cursorclass": pymysql.cursors.DictCursor,

    "autocommit": True,

    "connect_timeout": 8,
}


# ============================================================
# LOGIN
# ============================================================

ADMIN_USER = os.getenv(
    "REPORT_ADMIN_USER",
    "ebc"
)

ADMIN_PASSWORD_HASH = os.getenv(
    "REPORT_ADMIN_PASSWORD_HASH",
    ""
)

ADMIN_PASSWORD = os.getenv(
    "REPORT_ADMIN_PASSWORD",
    "1234"
)


# ============================================================
# TRANSLATIONS
# ============================================================

TRANSLATIONS = {

    "en": {

        "operations":
            "OPERATIONS / REPORTING",

        "report_login":
            "Report Login",

        "username":
            "Username",

        "password":
            "Password",

        "login":
            "Login",

        "daily_overview":
            "DAILY OVERVIEW",

        "bookings":
            "Transport bookings",

        "transport_bookings":
            "Transport bookings",

        "overview_help":
            "Review scheduled journeys and download the current report.",

        "logout":
            "Log out",

        "total":
            "Total bookings",

        "all_records":
            "All records",

        "selected_period":
            "Selected period",

        "booked":
            "Booked",

        "confirmed_records":
            "Confirmed records",

        "filter_report":
            "Filter report",

        "previous":
            "Previous",

        "next":
            "Next",

        "page":
            "Page",

        "filter_help":
            "Narrow the results by date, department, or destination.",

        "date_range":
            "Date range",

        "all_time":
            "All",

        "today":
            "Today",

        "from":
            "From",

        "to":
            "To",

        "department":
            "Department",

        "destination":
            "Destination",

        "all":
            "All",

        "apply":
            "Apply filters",

        "excel":
            "Download Excel",

        "pdf":
            "Download PDF",

        "print":
            "Print report",

        "full_name":
            "Full Name",

        "travel_time":
            "Travel Time",

        "travel_date":
            "Travel Date",

        "phone_number":
            "Phone Number",

        "booking_time":
            "Booking Time",

        "status":
            "Status",

        "empty":
            "No bookings found.",

        "search":
            "",

        "language":
            "አማርኛ",

        "invalid_login":
            "Invalid username or password.",

        "guest_bookings":
            "Guest bookings",

        "guest_type":
            "Guest type",

        "guest_search":
            "Guest name or phone",

        "user_phone_number":
            "User phone number",

        "booking_day":
            "Booking day",

        "arrival_time":
            "Arrival time",

        "return_destination":
            "Return destination",

        "return_time":
            "Return time",

        "created_at":
            "Submitted at",

        "guest_total":
            "Total guest bookings",

        "guest_period":
            "Guest bookings in period",
    },

    "am": {

        "operations":
            "ኦፕሬሽን / ሪፖርት",

        "report_login":
            "የሪፖርት መግቢያ",

        "username":
            "የተጠቃሚ ስም",

        "password":
            "የይለፍ ቃል",

        "login":
            "ግባ",

        "daily_overview":
            "የዕለቱ አጠቃላይ እይታ",

        "bookings":
            "የትራንስፖርት ቦታ ማስያዣዎች",

        "transport_bookings":
            "የትራንስፖርት ቦታ ማስያዣዎች",

        "overview_help":
            "የታቀዱ ጉዞዎችን ይመልከቱ እና የአሁኑን ሪፖርት ያውርዱ።",

        "logout":
            "ውጣ",

        "total":
            "ጠቅላላ ቦታ ማስያዣዎች",

        "all_records":
            "ሁሉም መዝገቦች",

        "selected_period":
            "በተመረጠው ጊዜ",

        "booked":
            "የተያዘ",

        "confirmed_records":
            "የተረጋገጡ መዝገቦች",

        "filter_report":
            "ሪፖርት አጣራ",

        "previous":
            "ቀዳሚ",

        "next":
            "ቀጣይ",

        "page":
            "ገጽ",

        "filter_help":
            "ውጤቶችን በቀን፣ በዲፓርትመንት ወይም በመድረሻ ያጣሩ።",

        "date_range":
            "የቀን ክልል",

        "all_time":
            "ሁሉም",

        "today":
            "ዛሬ",

        "from":
            "ከ",

        "to":
            "እስከ",

        "department":
            "ዲፓርትመንት",

        "destination":
            "መድረሻ",

        "all":
            "ሁሉም",

        "apply":
            "አጣራ",

        "excel":
            "Excel አውርድ",

        "pdf":
            "PDF አውርድ",

        "print":
            "ሪፖርት አትም",

        "full_name":
            "ሙሉ ስም",

        "travel_time":
            "የጉዞ ሰዓት",

        "travel_date":
            "የጉዞ ቀን",

        "phone_number":
            "ስልክ ቁጥር",

        "booking_time":
            "የቦታ ማስያዣ ጊዜ",

        "status":
            "ሁኔታ",

        "empty":
            "ምንም የተገኙ ቦታ ማስያዣዎች የሉም።",

        "search":
            "ስም፣ ስልክ ወይም መድረሻ ፈልግ",

        "language":
            "English",

        "invalid_login":
            "የተጠቃሚ ስም ወይም የይለፍ ቃል ልክ አይደለም።",

        "guest_bookings":
            "የእንግዳ ማስያዣዎች",

        "guest_type":
            "የእንግዳ ዓይነት",

        "guest_search":
            "የእንግዳ ስም ወይም ስልክ",

        "user_phone_number":
            "የተጠቃሚ ስልክ ቁጥር",

        "booking_day":
            "የጉዞ ቀን",

        "arrival_time":
            "የመድረሻ ሰዓት",

        "return_destination":
            "የመመለሻ መድረሻ",

        "return_time":
            "የመመለሻ ሰዓት",

        "created_at":
            "የተመዘገበበት ጊዜ",

        "guest_total":
            "ጠቅላላ የእንግዳ ማስያዣዎች",

        "guest_period":
            "በተመረጠው ጊዜ የእንግዳ ማስያዣዎች",
    }
}


# ============================================================
# HELPERS
# ============================================================

def current_language():

    language = request.args.get("lang")

    if language in TRANSLATIONS:
        session["language"] = language

    return session.get(
        "language",
        "en"
    )


def localized_url(endpoint, **values):

    values["lang"] = session.get(
        "language",
        "en"
    )

    return url_for(
        endpoint,
        **values
    )


def now_addis():

    return datetime.now(TZ)


def get_db():

    return pymysql.connect(
        **DB_CONFIG
    )


def login_required(fn):

    @wraps(fn)
    def wrapper(*args, **kwargs):

        if not session.get(
            "report_logged_in"
        ):
            return redirect(
                url_for(
                    "login",
                    next=request.path
                )
            )

        return fn(
            *args,
            **kwargs
        )

    return wrapper


def verify_admin(
    username,
    password
):

    if username != ADMIN_USER:
        return False

    if ADMIN_PASSWORD_HASH:
        return check_password_hash(
            ADMIN_PASSWORD_HASH,
            password
        )

    return password == ADMIN_PASSWORD


# ============================================================
# NORMAL BOOKINGS
# ============================================================

def booking_filters(
    start_date=None,
    end_date=None,
    travel_time=None,
    destination=None,
    query=None
):

    clauses = []
    params = []

    if start_date:
        clauses.append(
            "DATE(b.booking_time) >= %s"
        )
        params.append(start_date)

    if end_date:
        clauses.append(
            "DATE(b.booking_time) <= %s"
        )
        params.append(end_date)

    if travel_time:
        clauses.append(
            "COALESCE(t.travel_time,'')=%s"
        )
        params.append(travel_time)

    if destination:
        clauses.append(
            "COALESCE(d.destination_name,'')=%s"
        )
        params.append(destination)

    if query:

        clauses.append(
            "("
            "COALESCE(b.full_name,'') LIKE %s "
            "OR COALESCE(b.department,'') LIKE %s "
            "OR COALESCE(b.phone_number,'') LIKE %s"
            ")"
        )

        params.extend(
            [f"%{query}%"] * 3
        )

    return (
        " AND ".join(clauses) or "1=1",
        params
    )


def fetch_bookings(
    start_date=None,
    end_date=None,
    travel_time=None,
    destination=None,
    query=None,
    limit=None,
    offset=0
):

    where_clause, params = booking_filters(
        start_date,
        end_date,
        travel_time,
        destination,
        query
    )

    sql = f"""
        SELECT
            b.id,

            COALESCE(
                b.phone_number,
                ''
            ) AS phone_number,

            COALESCE(
                b.full_name,
                ''
            ) AS full_name,

            COALESCE(
                b.department,
                ''
            ) AS department,

            COALESCE(
                d.destination_name,
                ''
            ) AS destination,

            COALESCE(
                t.travel_time,
                ''
            ) AS travel_time,

            b.travel_date,
            b.booking_time

        FROM bookings b

        LEFT JOIN destinations d
            ON b.destination_id = d.id

        LEFT JOIN travel_time t
            ON b.travel_time_id = t.id

        WHERE {where_clause}

        ORDER BY
            b.booking_time DESC,
            b.id DESC
    """

    if limit is not None:

        sql += """
            LIMIT %s OFFSET %s
        """

        params.extend([
            limit,
            offset
        ])

    conn = get_db()

    try:

        with conn.cursor() as cur:

            cur.execute(
                sql,
                params
            )

            return cur.fetchall()

    finally:

        conn.close()


def count_bookings(
    start_date=None,
    end_date=None,
    travel_time=None,
    destination=None,
    query=None
):

    where_clause, params = booking_filters(
        start_date,
        end_date,
        travel_time,
        destination,
        query
    )

    conn = get_db()

    try:

        with conn.cursor() as cur:

            cur.execute(
                f"""
                SELECT COUNT(*) AS total

                FROM bookings b

                LEFT JOIN destinations d
                    ON b.destination_id = d.id

                LEFT JOIN travel_time t
                    ON b.travel_time_id = t.id

                WHERE {where_clause}
                """,
                params
            )

            return cur.fetchone()["total"]

    finally:

        conn.close()


# ============================================================
# GUEST BOOKINGS
# ============================================================

def guest_booking_filters(
    start_date=None,
    end_date=None,
    destination=None,
    query=None,
    phone_number=None
):

    clauses = []
    params = []

    if start_date:

        clauses.append(
            "g.booking_day >= %s"
        )

        params.append(
            start_date
        )

    if end_date:

        clauses.append(
            "g.booking_day <= %s"
        )

        params.append(
            end_date
        )

    if destination:

        clauses.append(
            "COALESCE(g.destination, '') = %s"
        )

        params.append(
            destination
        )

    # Search the REGISTERED USER phone first.
    # If it is empty, use the guest phone.
    if phone_number:

        clauses.append(
            """
            COALESCE(
                NULLIF(u.phone_number, ''),
                NULLIF(g.phone_number, ''),
                ''
            ) LIKE %s
            """
        )

        params.append(
            f"%{phone_number}%"
        )

    if query:

        clauses.append(
            """
            (
                COALESCE(g.full_name, '') LIKE %s
                OR COALESCE(g.phone_number, '') LIKE %s
                OR COALESCE(u.phone_number, '') LIKE %s
                OR COALESCE(g.destination, '') LIKE %s
            )
            """
        )

        params.extend(
            [f"%{query}%"] * 4
        )

    return (
        " AND ".join(clauses) or "1=1",
        params
    )


def fetch_guest_bookings(
    start_date=None,
    end_date=None,
    destination=None,
    query=None,
    limit=None,
    offset=0,
    phone_number=None
):

    where_clause, params = guest_booking_filters(
        start_date,
        end_date,
        destination,
        query,
        phone_number
    )

    sql = f"""
        SELECT

            g.id,

            g.telegram_user_id,

            COALESCE(
                NULLIF(g.full_name, ''),
                NULLIF(u.full_name, ''),
                ''
            ) AS full_name,

            /*
             * USER PHONE NUMBER
             *
             * This comes automatically from:
             * users.phone_number
             */
            COALESCE(
                NULLIF(u.phone_number, ''),
                ''
            ) AS user_phone_number,

            /*
             * GUEST PHONE NUMBER
             *
             * This comes from:
             * guest_bookings.phone_number
             */
            COALESCE(
                NULLIF(g.phone_number, ''),
                ''
            ) AS phone_number,

            COALESCE(
                u.full_name,
                ''
            ) AS user_name,

            COALESCE(
                u.department,
                ''
            ) AS department,

            COALESCE(
                u.role,
                ''
            ) AS role,

            COALESCE(
                g.destination,
                ''
            ) AS destination,

            g.booking_day,

            g.arrival_time,

            '' AS return_destination,

            g.return_time,

            '' AS guest_type,

            g.created_at

        FROM guest_bookings g

        /*
         * AUTOMATIC USER MAPPING
         */
        LEFT JOIN users u
            ON u.telegram_user_id =
               g.telegram_user_id

        WHERE {where_clause}

        ORDER BY
            g.booking_day DESC,
            g.arrival_time DESC,
            g.id DESC
    """

    if limit is not None:

        sql += """
            LIMIT %s OFFSET %s
        """

        params.extend([
            limit,
            offset
        ])

    conn = get_db()

    try:

        with conn.cursor() as cur:

            cur.execute(
                sql,
                params
            )

            return cur.fetchall()

    finally:

        conn.close()


def count_guest_bookings(
    start_date=None,
    end_date=None,
    destination=None,
    query=None,
    phone_number=None
):

    where_clause, params = guest_booking_filters(
        start_date,
        end_date,
        destination,
        query,
        phone_number
    )

    conn = get_db()

    try:

        with conn.cursor() as cur:

            cur.execute(
                f"""
                SELECT COUNT(*) AS total

                FROM guest_bookings g

                LEFT JOIN users u
                    ON u.telegram_user_id =
                       g.telegram_user_id

                WHERE {where_clause}
                """,
                params
            )

            return cur.fetchone()["total"]

    finally:

        conn.close()


# ============================================================
# STATISTICS
# ============================================================

def stats(
    start_date,
    end_date
):

    booking_clauses = []
    guest_clauses = []

    booking_params = []
    guest_params = []

    if start_date:

        booking_clauses.append(
            "DATE(booking_time) >= %s"
        )

        booking_params.append(
            start_date
        )

        guest_clauses.append(
            "booking_day >= %s"
        )

        guest_params.append(
            start_date
        )

    if end_date:

        booking_clauses.append(
            "DATE(booking_time) <= %s"
        )

        booking_params.append(
            end_date
        )

        guest_clauses.append(
            "booking_day <= %s"
        )

        guest_params.append(
            end_date
        )

    booking_where = (
        "WHERE " +
        " AND ".join(booking_clauses)
        if booking_clauses
        else ""
    )

    guest_where = (
        "WHERE " +
        " AND ".join(guest_clauses)
        if guest_clauses
        else ""
    )

    conn = get_db()

    try:

        with conn.cursor() as cur:

            cur.execute(
                f"""
                SELECT

                    (
                        SELECT COUNT(*)
                        FROM bookings
                    ) AS total,

                    (
                        SELECT COUNT(*)
                        FROM bookings
                        {booking_where}
                    ) AS booked,

                    (
                        SELECT COUNT(*)
                        FROM guest_bookings
                    ) AS guest_total,

                    (
                        SELECT COUNT(*)
                        FROM guest_bookings
                        {guest_where}
                    ) AS guest_booked,

                    0 AS pending,

                    0 AS rejected
                """,
                booking_params + guest_params
            )

            return cur.fetchone()

    finally:

        conn.close()


# ============================================================
# FILTERS
# ============================================================

def filters():

    today = now_addis().date()

    period = request.args.get(
        "period"
    )

    if period == "all":

        start_date = ""
        end_date = ""

    elif period == "today":

        start_date = str(today)
        end_date = str(today)

    elif (
        "start_date" in request.args
        or
        "end_date" in request.args
    ):

        start_date = request.args.get(
            "start_date",
            ""
        )

        end_date = request.args.get(
            "end_date",
            ""
        )

    else:

        start_date = str(today)
        end_date = str(today)

    return (
        start_date,
        end_date,
        request.args.get(
            "travel_time"
        ) or "",
        request.args.get(
            "destination"
        ) or "",
        request.args.get(
            "q"
        ) or ""
    )


# ============================================================
# DASHBOARD
# ============================================================

@app.route("/")
@login_required
def dashboard():

    language = current_language()

    (
        start,
        end,
        travel_time,
        destination,
        query
    ) = filters()

    try:

        page = max(
            int(
                request.args.get(
                    "page",
                    "1"
                )
            ),
            1
        )

    except ValueError:

        page = 1

    per_page = 10

    filtered_total = count_bookings(
        start,
        end,
        travel_time or None,
        destination or None,
        query or None
    )

    total_pages = max(
        ceil(
            filtered_total /
            per_page
        ),
        1
    )

    page = min(
        page,
        total_pages
    )

    rows = fetch_bookings(
        start,
        end,
        travel_time or None,
        destination or None,
        query or None,
        limit=per_page,
        offset=(
            page - 1
        ) * per_page
    )

    # --------------------------------------------------------
    # GUEST BOOKINGS PAGINATION
    # --------------------------------------------------------

    try:

        guest_page = max(
            int(
                request.args.get(
                    "guest_page",
                    "1"
                )
            ),
            1
        )

    except ValueError:

        guest_page = 1

    guest_phone_number = request.args.get(
        "guest_phone_number",
        ""
    ).strip()

    guest_total = count_guest_bookings(
        start,
        end,
        destination or None,
        query or None,
        guest_phone_number or None
    )

    guest_per_page = 2

    guest_total_pages = max(
        ceil(
            guest_total /
            guest_per_page
        ),
        1
    )

    guest_page = min(
        guest_page,
        guest_total_pages
    )

    guest_rows = fetch_guest_bookings(
        start,
        end,
        destination or None,
        query or None,
        limit=guest_per_page,
        offset=(
            guest_page - 1
        ) * guest_per_page,
        phone_number=(
            guest_phone_number
            or None
        )
    )

    st = stats(
        start,
        end
    )

    # --------------------------------------------------------
    # DROPDOWN DATA
    # --------------------------------------------------------

    conn = get_db()

    try:

        with conn.cursor() as cur:

            cur.execute(
                """
                SELECT DISTINCT
                    COALESCE(
                        department,
                        ''
                    ) AS department

                FROM bookings

                WHERE department IS NOT NULL
                  AND department <> ''

                ORDER BY department
                """
            )

            departments = [
                x["department"]
                for x in cur.fetchall()
            ]

            cur.execute(
                """
                SELECT travel_time
                FROM travel_time
                ORDER BY travel_time
                """
            )

            travel_times = [
                x["travel_time"]
                for x in cur.fetchall()
            ]

            cur.execute(
                """
                SELECT destination_name
                FROM destinations
                WHERE is_active = 1
                ORDER BY destination_name
                """
            )

            destinations = [
                x["destination_name"]
                for x in cur.fetchall()
            ]

    finally:

        conn.close()

    report = request.args.get(
        "report",
        "bookings"
    )

    if report not in (
        "bookings",
        "guest-bookings"
    ):

        report = "bookings"

    date_period = (
        "all"
        if not start and not end
        else "today"
    )

    return render_template(
        "dashboard.html",

        rows=rows,

        guest_rows=guest_rows,

        stats=st,

        report=report,

        date_period=date_period,

        start_date=start,

        end_date=end,

        travel_time=travel_time,

        destination=destination,

        guest_phone_number=(
            guest_phone_number
        ),

        departments=departments,

        travel_times=travel_times,

        query=query,

        destinations=destinations,

        page=page,

        total_pages=total_pages,

        guest_page=guest_page,

        guest_total_pages=(
            guest_total_pages
        ),

        generated_at=(
            now_addis().strftime(
                "%Y-%m-%d %H:%M:%S"
            )
        ),

        language=language,

        text=TRANSLATIONS[
            language
        ]
    )


# ============================================================
# REPORT ROUTES
# ============================================================

@app.route("/bookings")
@login_required
def bookings_page():

    language = current_language()

    return redirect(
        url_for(
            "dashboard",
            lang=language,
            report="bookings"
        )
    )


@app.route("/guest-bookings")
@login_required
def guest_bookings_page():

    language = current_language()

    return redirect(
        url_for(
            "dashboard",
            lang=language,
            report="guest-bookings"
        )
    )


# ============================================================
# LOGIN
# ============================================================

@app.route(
    "/login",
    methods=["GET", "POST"]
)
def login():

    language = current_language()

    if request.method == "POST":

        if verify_admin(
            request.form.get(
                "username",
                ""
            ),
            request.form.get(
                "password",
                ""
            )
        ):

            session[
                "report_logged_in"
            ] = True

            return redirect(
                request.args.get(
                    "next"
                )
                or
                url_for("dashboard")
            )

        flash(
            TRANSLATIONS[
                language
            ]["invalid_login"],
            "error"
        )

    return render_template(
        "login.html",
        language=language,
        text=TRANSLATIONS[
            language
        ]
    )


@app.route("/logout")
def logout():

    session.clear()

    return redirect(
        url_for("login")
    )


# ============================================================
# EXCEL EXPORT
# ============================================================

@app.route("/export/excel")
@login_required
def export_excel():

    (
        start,
        end,
        travel_time,
        destination,
        query
    ) = filters()

    guest_phone_number = (
        request.args.get(
            "guest_phone_number",
            ""
        ).strip()
        or None
    )

    rows = fetch_bookings(
        start,
        end,
        travel_time or None,
        destination or None,
        query or None
    )

    guest_rows = fetch_guest_bookings(
        start,
        end,
        destination or None,
        query or None,
        phone_number=guest_phone_number
    )

    wb = Workbook()

    ws = wb.active
    ws.title = "Transport Report"

    headers = [
        "Booking ID",
        "Full Name",
        "Phone Number",
        "Department",
        "Destination",
        "Travel Time",
        "Travel Date",
        "Booking Time"
    ]

    ws.append(headers)

    for cell in ws[1]:

        cell.font = Font(
            bold=True,
            color="FFFFFF"
        )

        cell.fill = PatternFill(
            "solid",
            fgColor="C62828"
        )

        cell.alignment = Alignment(
            horizontal="center"
        )

    for r in rows:

        ws.append([
            r["id"],
            r["full_name"],
            r["phone_number"],
            r["department"],
            r["destination"],
            r["travel_time"],
            str(
                r["travel_date"]
                or ""
            ),
            str(
                r["booking_time"]
                or ""
            )
        ])

    # --------------------------------------------------------
    # GUEST BOOKINGS SHEET
    # --------------------------------------------------------

    guest_ws = wb.create_sheet(
        "Guest Bookings"
    )

    guest_headers = [
        "Booking ID",
        "Guest Name",
        "User Phone Number",
        "Phone Number",
        "Department",
        "Role",
        "Destination",
        "Booking Day",
        "Arrival Time",
        "Return Destination",
        "Return Time",
        "Guest Type",
        "Submitted At"
    ]

    guest_ws.append(
        guest_headers
    )

    for guest in guest_rows:

        guest_ws.append([
            guest["id"],
            guest["full_name"],
            guest[
                "user_phone_number"
            ],
            guest[
                "phone_number"
            ],
            guest[
                "department"
            ],
            guest[
                "role"
            ],
            guest[
                "destination"
            ],
            str(
                guest["booking_day"]
                or ""
            ),
            str(
                guest["arrival_time"]
                or ""
            ),
            guest[
                "return_destination"
            ],
            str(
                guest["return_time"]
                or ""
            ),
            guest[
                "guest_type"
            ],
            str(
                guest["created_at"]
                or ""
            )
        ])

    # --------------------------------------------------------
    # EXCEL FORMATTING
    # --------------------------------------------------------

    for sheet in (
        ws,
        guest_ws
    ):

        for cell in sheet[1]:

            cell.font = Font(
                bold=True,
                color="FFFFFF"
            )

            cell.fill = PatternFill(
                "solid",
                fgColor="C62828"
            )

            cell.alignment = Alignment(
                horizontal="center"
            )

        for col in sheet.columns:

            sheet.column_dimensions[
                col[0].column_letter
            ].width = min(
                max(
                    len(
                        str(
                            x.value
                            or ""
                        )
                    )
                    for x in col
                ) + 2,
                35
            )

    out = BytesIO()

    wb.save(out)

    out.seek(0)

    return send_file(
        out,
        as_attachment=True,
        download_name=(
            f"transport_report_"
            f"{start}_to_{end}.xlsx"
        ),
        mimetype=(
            "application/vnd.openxmlformats-"
            "officedocument.spreadsheetml.sheet"
        )
    )


# ============================================================
# PDF EXPORT
# ============================================================

@app.route("/export/pdf")
@login_required
def export_pdf():

    report = request.args.get(
        "report",
        "bookings"
    )

    if report not in (
        "bookings",
        "guest-bookings"
    ):
        report = "bookings"

    (
        start,
        end,
        travel_time,
        destination,
        query
    ) = filters()

    guest_phone_number = (
        request.args.get(
            "guest_phone_number",
            ""
        ).strip()
        or None
    )

    rows = []
    guest_rows = []

    if report == "bookings":
        rows = fetch_bookings(
            start,
            end,
            travel_time or None,
            destination or None,
            query or None
        )
    else:
        guest_rows = fetch_guest_bookings(
            start,
            end,
            destination or None,
            query or None,
            phone_number=guest_phone_number
        )

    out = BytesIO()

    doc = SimpleDocTemplate(
        out,
        pagesize=landscape(A4),
        rightMargin=24,
        leftMargin=24,
        topMargin=24,
        bottomMargin=24
    )

    styles = getSampleStyleSheet()

    title_style = styles[
        "Title"
    ].clone(
        "PdfTitle"
    )

    title_style.fontName = (
        PDF_LATIN_BOLD
    )

    story = [
        Paragraph(
            "EBC TRANSPORT REPORT",
            title_style
        ),

        Spacer(1, 12)
    ]

    # --------------------------------------------------------
    # NORMAL BOOKINGS PDF
    # --------------------------------------------------------

    data = [[
        pdf_cell(
            value,
            bold=True
        )

        for value in [
            "#",
            "Full Name",
            "Phone Number",
            "Department",
            "Destination",
            "Travel Time",
            "Travel Date",
            "Booking Time"
        ]
    ]]

    for i, r in enumerate(
        rows,
        1
    ):

        data.append([
            pdf_cell(value)

            for value in [
                i,
                r["full_name"],
                r["phone_number"],
                r["department"],
                r["destination"],
                r["travel_time"],
                str(
                    r["travel_date"]
                    or ""
                ),
                str(
                    r["booking_time"]
                    or ""
                )
            ]
        ])

    table = Table(
        data,
        repeatRows=1
    )

    table.setStyle(
        TableStyle([
            (
                "BACKGROUND",
                (0, 0),
                (-1, 0),
                colors.HexColor(
                    "#C62828"
                )
            ),

            (
                "TEXTCOLOR",
                (0, 0),
                (-1, 0),
                colors.white
            ),

            (
                "GRID",
                (0, 0),
                (-1, -1),
                0.4,
                colors.grey
            ),

            (
                "FONTSIZE",
                (0, 0),
                (-1, -1),
                7
            ),

            (
                "ROWBACKGROUNDS",
                (0, 1),
                (-1, -1),
                [
                    colors.white,
                    colors.HexColor(
                        "#F7F7F7"
                    )
                ]
            )
        ])
    )

    story.extend([
        table,
        Spacer(1, 18),

        Paragraph(
            "GUEST BOOKINGS",
            title_style
        ),

        Spacer(1, 8)
    ])

    # --------------------------------------------------------
    # GUEST BOOKINGS PDF
    # --------------------------------------------------------

    guest_data = [[
        pdf_cell(
            value,
            bold=True
        )

        for value in [
            "#",
            "Full Name",
            "Phone Number",
            "Destination",
            "Booking day",
            "Arrival time",
            "Return time",
            "User phone number",
            "Submitted at"
        ]
    ]]

    for guest in guest_rows:

        guest_data.append([
            pdf_cell(value)

            for value in [
                guest["id"],
                guest["full_name"],
                guest[
                    "phone_number"
                ],
                guest[
                    "destination"
                ],
                str(
                    guest[
                        "booking_day"
                    ]
                    or ""
                ),
                str(
                    guest[
                        "arrival_time"
                    ]
                    or ""
                ),
                str(
                    guest[
                        "return_time"
                    ]
                    or ""
                ),
                guest[
                    "user_phone_number"
                ],
                str(
                    guest[
                        "created_at"
                    ]
                    or ""
                )
            ]
        ])

    guest_table = Table(
        guest_data,
        repeatRows=1
    )

    guest_table.setStyle(
        TableStyle([
            (
                "BACKGROUND",
                (0, 0),
                (-1, 0),
                colors.HexColor(
                    "#C62828"
                )
            ),

            (
                "TEXTCOLOR",
                (0, 0),
                (-1, 0),
                colors.white
            ),

            (
                "GRID",
                (0, 0),
                (-1, -1),
                0.4,
                colors.grey
            ),

            (
                "FONTSIZE",
                (0, 0),
                (-1, -1),
                6
            ),

            (
                "ROWBACKGROUNDS",
                (0, 1),
                (-1, -1),
                [
                    colors.white,
                    colors.HexColor(
                        "#F7F7F7"
                    )
                ]
            )
        ])
    )

    story.append(
        guest_table
    )

    if report == "guest-bookings":
        story = story[:2] + story[4:]
    else:
        story = story[:2] + [table]

    doc.build(
        story
    )

    out.seek(0)

    return send_file(
        out,
        as_attachment=True,
        download_name=(
            f"transport_report_"
            f"{start}_to_{end}.pdf"
        ),
        mimetype="application/pdf"
    )


# ============================================================
# EXPORT ROUTE
# ============================================================

@app.route("/export/<kind>")
@login_required
def export(kind):

    if kind == "excel":
        return export_excel()

    if kind == "pdf":
        return export_pdf()

    return "Unsupported export", 404


# ============================================================
# HEALTH
# ============================================================

@app.route("/health")
def health():

    try:

        c = get_db()

        c.close()

        return {
            "status": "ok",
            "database": "connected",
            "time": now_addis().isoformat()
        }

    except Exception as e:

        return {
            "status": "error",
            "database": str(e)
        }, 500


# ============================================================
# START SERVER
# ============================================================

if __name__ == "__main__":

    host = os.getenv(
        "WEB_HOST",
        "0.0.0.0"
    )

    port = int(
        os.getenv(
            "WEB_PORT",
            "5000"
        )
    )

    while port < 65536:

        with socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM
        ) as probe:

            try:

                probe.bind(
                    (host, port)
                )

            except OSError:

                port += 1

            else:

                break

    else:

        raise RuntimeError(
            "No available port found"
        )

    threading.Timer(
        1,
        lambda: webbrowser.open(
            f"http://127.0.0.1:{port}"
        )
    ).start()

    app.run(
        host=host,
        port=port,
        debug=False
    )