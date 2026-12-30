import asyncio
import fcntl
import os
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo
import pymysql

from telegram import (
    Update,
    Message,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    ChatPermissions,
)
from telegram.error import Conflict, Forbidden, BadRequest, TelegramError
from telegram.constants import ChatMemberStatus
from telegram.ext import (
    Application,
    ExtBot,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ChatMemberHandler,
    ContextTypes,
    ConversationHandler,
    filters,
)


class AutoDeleteBot(ExtBot):
    async def send_message(self, *args: Any, **kwargs: Any) -> Message:
        message = await super().send_message(*args, **kwargs)
        asyncio.create_task(
            self._delete_message_after_minute(message.chat_id, message.message_id)
        )
        return message

    async def _delete_message_after_minute(self, chat_id: int, message_id: int) -> None:
        await asyncio.sleep(60)
        try:
            await self.delete_message(chat_id=chat_id, message_id=message_id)
        except BadRequest as exc:
            if "message to delete not found" not in str(exc).lower():
                print(f"AUTO-DELETE MESSAGE ERROR ({chat_id}/{message_id}): {exc}")
        except TelegramError as exc:
            print(f"AUTO-DELETE MESSAGE ERROR ({chat_id}/{message_id}): {exc}")


async def schedule_incoming_message_deletion(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    message = update.effective_message
    if message is None:
        return
    asyncio.create_task(
        delete_message_after_minute(context.bot, message.chat_id, message.message_id)
    )


async def delete_message_after_minute(
    bot: ExtBot, chat_id: int, message_id: int
) -> None:
    await asyncio.sleep(60)
    try:
        await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except BadRequest as exc:
        if "message to delete not found" not in str(exc).lower():
            print(f"AUTO-DELETE INCOMING MESSAGE ERROR ({chat_id}/{message_id}): {exc}")
    except TelegramError as exc:
        print(f"AUTO-DELETE INCOMING MESSAGE ERROR ({chat_id}/{message_id}): {exc}")


# ============================================================
# CONFIGURATION
# ============================================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "8742354564:AAFWb7HP_1nC32KOCGOp-zAWZpTsnEUwN_o").strip()
CHAT_ID = int(os.getenv("CHAT_ID", "-5276641052"))
REPORT_URL = os.getenv(
    "TRANSPORT_WEB_URL",
    os.getenv("REPORT_URL", "http://192.168.3.19:5000/")
)
GROUP_INVITE_URL = os.getenv("GROUP_INVITE_URL", "").strip()
TIMEZONE = ZoneInfo("Africa/Addis_Ababa")

DB_CONFIG = {
    "host": os.getenv("MYSQL_HOST", "localhost"),
    "port": int(os.getenv("MYSQL_PORT", "3306")),
    "user": os.getenv("MYSQL_USER", "root"),
    "password": os.getenv("MYSQL_PASSWORD", "pass@1234"),
    "database": os.getenv("MYSQL_DATABASE", "transport"),
    "cursorclass": pymysql.cursors.DictCursor,
    "autocommit": True,
}

# ============================================================
# SINGLE INSTANCE LOCK
# ============================================================
1

# Telegram only accepts one getUpdates poller per bot token, so a second
# running instance would immediately terminate the first one. The lock file
# makes sure that only one instance of this script can run at a time.

LOCK_FILE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), ".transport_bot.lock"
)
AUTO_MENU_STATE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), ".transport_bot_menu_message_id"
)


def acquire_instance_lock() -> int | None:
    """Take an exclusive lock on the lock file.

    Returns the file descriptor that keeps the lock (it has to be kept open for
    as long as the instance runs, otherwise the lock would be lost), or None
    if another instance already holds the lock.
    """
    lock_fd = os.open(LOCK_FILE_PATH, os.O_CREAT | os.O_RDWR, 0o666)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        # Another bot instance is already running.
        os.close(lock_fd)
        return None
    return lock_fd


def release_instance_lock(lock_fd: int) -> None:
    """Release the instance lock held on ``lock_fd``."""
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
    except OSError:
        pass
    os.close(lock_fd)


# ============================================================
# CONVERSATION STATES
# ============================================================

(
    FULL_NAME,
    PHONE_NUMBER,
    DEPARTMENT,
    DESTINATION,
    TRAVEL_DATE,
    TRAVEL_TIME,
    CONFIRM,
) = range(7)

REG_FULL_NAME, REG_PHONE = range(20, 22)

# Guest booking conversation states
(
    GUEST_FULL_NAME,
    GUEST_PHONE,
    GUEST_DESTINATION,
    GUEST_BOOKING_DAY,
    GUEST_ARRIVAL_TIME,
    GUEST_RETURN_TIME,
    GUEST_CONFIRM,
) = range(30, 37)


# ============================================================
# DATABASE HELPERS & INITIALIZATION
# ============================================================

def get_db():
    return pymysql.connect(**DB_CONFIG)


def column_exists(cursor, table_name: str, column_name: str) -> bool:
    cursor.execute(
        """
        SELECT COUNT(*) AS total
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
          AND COLUMN_NAME = %s
        """,
        (table_name, column_name),
    )
    result = cursor.fetchone()
    return bool(result and result["total"] > 0)


def init_database():
    conn = get_db()
    cursor = conn.cursor()

    try:
        # 1. Users Table
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INT AUTO_INCREMENT PRIMARY KEY,
                telegram_user_id BIGINT NOT NULL UNIQUE,
                full_name VARCHAR(150) NOT NULL,
                phone_number VARCHAR(30) NULL,
                role ENUM('STAFF', 'ADMIN') NOT NULL DEFAULT 'STAFF',
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                    ON UPDATE CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        )

        if not column_exists(cursor, "users", "phone_number"):
            cursor.execute(
                "ALTER TABLE users ADD COLUMN phone_number VARCHAR(30) NULL AFTER full_name"
            )
        if not column_exists(cursor, "users", "role"):
            cursor.execute(
                "ALTER TABLE users ADD COLUMN role ENUM('STAFF', 'ADMIN') NOT NULL DEFAULT 'STAFF' AFTER phone_number"
            )

        # 2. Destinations Table
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS destinations (
                id INT AUTO_INCREMENT PRIMARY KEY,
                destination_name VARCHAR(255) NOT NULL UNIQUE,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        )

        # 3. Travel Time Table
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS travel_time (
                id INT AUTO_INCREMENT PRIMARY KEY,
                travel_time VARCHAR(50) NOT NULL UNIQUE,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        )

        # 4. Bookings Table
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS bookings (
                id INT AUTO_INCREMENT PRIMARY KEY,
                telegram_user_id BIGINT NOT NULL,
                service_type VARCHAR(50) NOT NULL DEFAULT 'መደበኛ',
                full_name VARCHAR(150) NOT NULL DEFAULT '',
                phone_number VARCHAR(30) NULL,
                department VARCHAR(150) NOT NULL DEFAULT '',
                employee_name VARCHAR(150) NOT NULL DEFAULT '',
                destination_id INT NULL,
                travel_time_id INT NULL,
                travel_date DATE NULL,
                passengers INT NOT NULL DEFAULT 1,
                booking_time DATETIME NOT NULL,
                INDEX idx_booking_user (telegram_user_id),
                INDEX idx_booking_date (travel_date),
                INDEX idx_destination (destination_id),
                INDEX idx_travel_time (travel_time_id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        )

        # 5. Guest Bookings Table
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS guest_bookings (
                id INT AUTO_INCREMENT PRIMARY KEY,
                telegram_user_id BIGINT NOT NULL,
                full_name VARCHAR(150) NOT NULL,
                phone_number VARCHAR(30) NULL,
                user_phone_number VARCHAR(30) NULL,
                destination VARCHAR(255) NOT NULL,
                booking_day DATE NOT NULL,
                arrival_time TIME NOT NULL,
                return_time TIME NULL,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_guest_user (telegram_user_id),
                INDEX idx_guest_day (booking_day)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        )

        # 6. Bookings Migrations
        migrations = [
            ("telegram_user_id", "ALTER TABLE bookings ADD COLUMN telegram_user_id BIGINT NULL AFTER id"),
            ("service_type", "ALTER TABLE bookings ADD COLUMN service_type VARCHAR(50) NOT NULL DEFAULT 'መደበኛ' AFTER telegram_user_id"),
            ("full_name", "ALTER TABLE bookings ADD COLUMN full_name VARCHAR(150) NOT NULL DEFAULT '' AFTER service_type"),
            ("phone_number", "ALTER TABLE bookings ADD COLUMN phone_number VARCHAR(30) NULL AFTER full_name"),
            ("department", "ALTER TABLE bookings ADD COLUMN department VARCHAR(150) NOT NULL DEFAULT '' AFTER phone_number"),
            ("employee_name", "ALTER TABLE bookings ADD COLUMN employee_name VARCHAR(150) NOT NULL DEFAULT '' AFTER department"),
            ("destination_id", "ALTER TABLE bookings ADD COLUMN destination_id INT NULL"),
            ("travel_time_id", "ALTER TABLE bookings ADD COLUMN travel_time_id INT NULL"),
            ("travel_date", "ALTER TABLE bookings ADD COLUMN travel_date DATE NULL"),
            ("passengers", "ALTER TABLE bookings ADD COLUMN passengers INT NOT NULL DEFAULT 1"),
            ("booking_time", "ALTER TABLE bookings ADD COLUMN booking_time DATETIME NULL"),
        ]

        for column, sql in migrations:
            if not column_exists(cursor, "bookings", column):
                try:
                    cursor.execute(sql)
                except Exception as exc:
                    print(f"Migration notice ({column}): {exc}")

        # 7. Foreign Keys
        cursor.execute(
            """
            SELECT COUNT(*) AS total
            FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
            WHERE TABLE_SCHEMA = DATABASE()
              AND TABLE_NAME = 'bookings'
              AND CONSTRAINT_NAME = 'fk_bookings_destination'
            """
        )
        if cursor.fetchone()["total"] == 0:
            try:
                cursor.execute(
                    """
                    ALTER TABLE bookings
                    ADD CONSTRAINT fk_bookings_destination
                    FOREIGN KEY (destination_id) REFERENCES destinations(id)
                    """
                )
            except Exception as exc:
                print(f"Destination FK warning: {exc}")

        cursor.execute(
            """
            SELECT COUNT(*) AS total
            FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
            WHERE TABLE_SCHEMA = DATABASE()
              AND TABLE_NAME = 'bookings'
              AND CONSTRAINT_NAME = 'fk_bookings_travel_time'
            """
        )
        if cursor.fetchone()["total"] == 0:
            try:
                cursor.execute(
                    """
                    ALTER TABLE bookings
                    ADD CONSTRAINT fk_bookings_travel_time
                    FOREIGN KEY (travel_time_id) REFERENCES travel_time(id)
                    """
                )
            except Exception as exc:
                print(f"Travel Time FK warning: {exc}")

        print("✅ Database initialized successfully.")

    finally:
        cursor.close()
        conn.close()


# ============================================================
# TIME & WINDOW CHECKS
# ============================================================

def current_datetime():
    return datetime.now(TIMEZONE)


def booking_window_open() -> bool:
    current = current_datetime().time()
    return time(6, 0) <= current < time(18, 0)


# ============================================================
# USER & GROUP MEMBERSHIP
# ============================================================

def get_user(telegram_user_id: int):
    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT * FROM users WHERE telegram_user_id = %s", (telegram_user_id,))
        return cursor.fetchone()
    finally:
        cursor.close()
        conn.close()


def upsert_user(telegram_user_id: int, name: str, phone_number: str = None):
    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            INSERT INTO users (telegram_user_id, full_name, phone_number)
            VALUES (%s, %s, %s)
            ON DUPLICATE KEY UPDATE
                full_name = VALUES(full_name),
                phone_number = COALESCE(VALUES(phone_number), phone_number)
            """,
            (telegram_user_id, name, phone_number),
        )
    finally:
        cursor.close()
        conn.close()


async def is_group_member(user_id: int, context: ContextTypes.DEFAULT_TYPE) -> bool:
    try:
        member = await context.bot.get_chat_member(chat_id=CHAT_ID, user_id=user_id)
        return member.status in {
            ChatMemberStatus.MEMBER,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.OWNER,
        }
    except Forbidden:
        print("GROUP MEMBERSHIP CHECK ERROR: Bot must be an administrator in the group.")
        return False
    except Exception as exc:
        print(f"GROUP MEMBERSHIP CHECK ERROR: {exc}")
        return False


def membership_keyboard():
    if not GROUP_INVITE_URL:
        return None

    return InlineKeyboardMarkup([
        [InlineKeyboardButton("👥 JOIN EBC TRANSPORT GROUP", url=GROUP_INVITE_URL)]
    ])


# ============================================================
# MENUS
# ============================================================

def bot_menu():
    """Main private-bot menu."""
    keyboard = [
        [
            InlineKeyboardButton("አምሺ ና ማልዳ ገቢ", callback_data="booking"),
            InlineKeyboardButton("የተጋባዥ እንግዶች", callback_data="BOOK_GUEST"),
        ],
        [InlineKeyboardButton("🚀 Open Achawach", callback_data="home_menu")],
    ]
    return InlineKeyboardMarkup(keyboard)


def booking_menu():
    """Menu shown after clicking 'አምሺ ና ማልዳ ገቢ'."""
    keyboard = [
        [
            InlineKeyboardButton("🌙 አምሺ", callback_data="BOOK_NIGHT"),
            InlineKeyboardButton("🌅 ማልዳ ገቢ", callback_data="BOOK_MORNING"),
        ],
    ]
    return InlineKeyboardMarkup(keyboard)


def group_menu(bot_username: str = "ebc_transport_bot"):
    """Buttons posted in group messages. 
    """
    keyboard = [
        [
            InlineKeyboardButton(
                "🚌 ቡኪ ያድርጉ ",
                url=f"https://t.me/{bot_username}?start=start",
            ),
        ],
        [
            InlineKeyboardButton(
                "📋 የእኔ ማስያዣ",
                url=f"https://t.me/{bot_username}?start=my_bookings",
            ),
            InlineKeyboardButton(
                "📊 ዳሽቦርድ",
                url=REPORT_URL,
            ),
        ],
    ]
    return InlineKeyboardMarkup(keyboard)


def phone_keyboard():
    return ReplyKeyboardMarkup(
        [[KeyboardButton("📱 Share Phone Number", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def home_text():
    now = current_datetime()
    window_is_open = time(6, 0) <= now.time() < time(18, 0)
    next_transition = datetime.combine(
        now.date(),
        time(18, 0) if window_is_open else time(6, 0),
        tzinfo=TIMEZONE,
    )
    if next_transition <= now:
        next_transition += timedelta(days=1)
    minutes_left = int((next_transition - now).total_seconds() + 59) // 60
    hours, minutes = divmod(minutes_left, 60)
    countdown_action = "እስኪዘጋ" if window_is_open else "እስኪከፈት"

    return f"""
🚌 <b>ኢቢሲ ትራንስፖርት ቡኪንግ</b>
━━━━━━━━━━━━━━━━━━
👋 እንኳን ደህና መጡ! ከታች ይምረጡ።
━━━━━━━━━━━━━━━━━━

⏰ <b>የማስያዣ ሰዓት</b>
<b>🟢 ክፍት — 12:00 ጥዋት እስከ 12:00 ምሽት</b>

<b>🔴 ዝግ — 12:00 ምሽት እስከ 12:00 ጥዋት</b>

<b>🟡  {countdown_action} የቀረው፦ {hours} ሰዓት {minutes} ደቂቃ</b>
━━━━━━━━━━━━━━━━━━
"""


def group_menu_text():
    return home_text()


async def send_home_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    chat = update.effective_chat
    if message is None or chat is None:
        return

    previous_message_id = context.user_data.pop("home_menu_message_id", None)
    if previous_message_id is not None:
        try:
            await context.bot.delete_message(
                chat_id=chat.id,
                message_id=previous_message_id,
            )
        except BadRequest as exc:
            if "message to delete not found" not in str(exc).lower():
                print(f"HOME MENU REPLACEMENT ERROR: {exc}")
        except TelegramError as exc:
            print(f"HOME MENU REPLACEMENT ERROR: {exc}")

    sent_message = await message.reply_text(
        home_text(),
        reply_markup=bot_menu(),
        parse_mode="HTML",
    )
    context.user_data["home_menu_message_id"] = sent_message.message_id


# ============================================================
# DESTINATIONS
# ============================================================

DESTS_PER_PAGE = 5


def get_destinations():
    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT id, destination_name FROM destinations WHERE is_active = TRUE ORDER BY id ASC")
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


def destinations_view(page: int = 0):
    destinations = get_destinations()
    total_count = len(destinations)
    total_pages = max(1, (total_count + DESTS_PER_PAGE - 1) // DESTS_PER_PAGE)
    page = max(0, min(page, total_pages - 1))

    start_idx = page * DESTS_PER_PAGE
    end_idx = start_idx + DESTS_PER_PAGE
    page_items = destinations[start_idx:end_idx]

    text = f"📍 <b>የትራንስፖርት መድረሻ መስመሮች ዝርዝር (ገጽ {page + 1}/{total_pages})፦</b>\n"
    text += "━━━━━━━━━━━━━━━━━━━━━━\n\n"

    for idx, d in enumerate(page_items, start=start_idx + 1):
        text += f"🔹 <b>መስመር {idx}፦</b>\n<code>{d['destination_name']}</code>\n\n"

    text += "━━━━━━━━━━━━━━━━━━━━━━\n"
    text += "👉 <b>ከታች ያሉትን ቁልፎች በመጫን መድረሻዎን ይምረጡ፦</b>"

    rows = []
    for idx, d in enumerate(page_items, start=start_idx + 1):
        first_place = d['destination_name'].split("፤")[0].split("፣")[0].strip()
        rows.append([
            InlineKeyboardButton(
                f"📍 መስመር {idx} ፡ {first_place} (ይምረጡ)",
                callback_data=f"DEST_{d['id']}"
            )
        ])

    if total_pages > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton("⬅️ ቀዳሚ", callback_data=f"DESTPAGE_{page - 1}"))
        else:
            nav_row.append(InlineKeyboardButton("▪️", callback_data="NOOP"))

        nav_row.append(InlineKeyboardButton(f"📄 {page + 1}/{total_pages}", callback_data="NOOP"))

        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton("ቀጣይ ➡️", callback_data=f"DESTPAGE_{page + 1}"))
        else:
            nav_row.append(InlineKeyboardButton("▪️", callback_data="NOOP"))
        rows.append(nav_row)

    rows.append([InlineKeyboardButton("❌ ሰርዝ (CANCEL)", callback_data="CANCEL")])
    return text, InlineKeyboardMarkup(rows)


# ============================================================
# AUTOMATIC SQL FILTERING FOR TRAVEL TIMES
# ============================================================

def get_travel_times(service_type="መደበኛ"):
    conn = get_db()
    cursor = conn.cursor()
    try:
        filter_keyword = None
        if service_type == "አምሺ":
            filter_keyword = "%ወጪ%"
        elif service_type == "ማልዳ ገቢ":
            filter_keyword = "%ገቢ%"

        if filter_keyword:
            cursor.execute(
                """
                SELECT id, travel_time 
                FROM travel_time 
                WHERE is_active = TRUE AND travel_time LIKE %s
                ORDER BY id ASC
                """,
                (filter_keyword,),
            )
            results = cursor.fetchall()
            if results:
                return results

        cursor.execute(
            "SELECT id, travel_time FROM travel_time WHERE is_active = TRUE ORDER BY id ASC"
        )
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


def travel_times_keyboard(service_type="መደበኛ"):
    times = get_travel_times(service_type)
    rows = []
    for row in times:
        rows.append([InlineKeyboardButton(f"⏰ {row['travel_time']}", callback_data=f"TIME_{row['id']}")])

    rows.append([InlineKeyboardButton("❌ ሰርዝ (CANCEL)", callback_data="CANCEL")])
    return InlineKeyboardMarkup(rows)


# ============================================================
# 1 DAY AUTO-DELETE JOB FOR BOOKING NOTIFICATIONS
# ============================================================

async def delete_message_job(context: ContextTypes.DEFAULT_TYPE):
    job_data = context.job.data
    try:
        await context.bot.delete_message(
            chat_id=job_data["chat_id"],
            message_id=job_data["message_id"]
        )
    except Exception as exc:
        print(f"Delete notice: {exc}")


# ============================================================
# START & USER REGISTRATION
# ============================================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    bot_info = await context.bot.get_me()

    # Keep the deep-link destination while a new user completes registration.
    # Telegram group-menu "Open" links use /start booking.
    if context.args:
        context.user_data["requested_start_action"] = context.args[0]
    requested_action = context.user_data.get("requested_start_action")

    if update.effective_chat.type in ("group", "supergroup"):
        await update.message.reply_text(
            group_menu_text(),
            reply_markup=group_menu(bot_info.username),
            parse_mode="HTML"
        )
        return ConversationHandler.END

    user = update.effective_user

    if not await is_group_member(user.id, context):
        await update.message.reply_text(
            """
❌ ACCESS DENIED
━━━━━━━━━━━━━━━━━━━━━━
ይህን የትራንስፖርት ማስያዣ አገልግሎት ለመጠቀም የEBC Transport Group አባል መሆን ያስፈልጋል።

እባክዎ መጀመሪያ ወደ Group ይቀላቀሉ።
""",
            reply_markup=membership_keyboard(),
        )
        return ConversationHandler.END

    if context.args:
        arg = context.args[0]
        if arg == "my_bookings":
            await show_my_bookings_message(update, context)
            return ConversationHandler.END
        elif arg == "my_profile":
            await show_my_profile_message(update, context)
            return ConversationHandler.END
        elif arg == "help":
            await show_help_message(update, context)
            return ConversationHandler.END

    existing_user = get_user(user.id)
    if not existing_user:
        context.user_data["registration_full_name"] = None
        await update.message.reply_text(
            """
📝 USER REGISTRATION
━━━━━━━━━━━━━━━━━━━━━━
👤 እባክዎ የተሳፋሪ ሙሉ ስም ያስገቡ።
"""
        )
        return REG_FULL_NAME

    if not existing_user.get("phone_number"):
        await update.message.reply_text(
            "📱 እባክዎ ስልክ ቁጥርዎን ያጋሩ ወይም ይጻፉ።",
            reply_markup=phone_keyboard(),
        )
        return REG_PHONE

    if requested_action == "booking":
        await update.message.reply_text(
            "🚌 <b>የትራንስፖርት ማስያዣ</b>\n\n"
            "እባክዎ የሚፈልጉትን የጉዞ አገልግሎት ይምረጡ፦",
            reply_markup=booking_menu(),
            parse_mode="HTML",
        )
        context.user_data.pop("requested_start_action", None)
    else:
        await send_home_menu(update, context)
    return ConversationHandler.END


async def registration_full_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    if len(name) < 2:
        await update.message.reply_text("❌ እባክዎ ትክክለኛ የተሳፋሪ ሙሉ ስም ያስገቡ።")
        return REG_FULL_NAME

    context.user_data["registration_full_name"] = name
    await update.message.reply_text(
        "📱 አሁን ስልክ ቁጥርዎን ያጋሩ ወይም ይጻፉ፦",
        reply_markup=phone_keyboard(),
    )
    return REG_PHONE


async def registration_phone(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.contact:
        phone = update.message.contact.phone_number
    else:
        phone = update.message.text.strip()

    clean_phone = phone.replace(" ", "").replace("-", "")
    if len(clean_phone) < 9:
        await update.message.reply_text(
            "❌ እባክዎ ትክክለኛ ስልክ ቁጥር ያስገቡ ወይም Share Phone Number የሚለውን ቁልፍ ይጫኑ፦",
            reply_markup=phone_keyboard(),
        )
        return REG_PHONE

    name = context.user_data.pop("registration_full_name", update.effective_user.full_name)
    upsert_user(update.effective_user.id, name, clean_phone)

    await update.message.reply_text(
        "✅ ምዝገባዎ ተጠናቋል።",
        reply_markup=ReplyKeyboardRemove(),
    )
    requested_action = context.user_data.pop("requested_start_action", None)
    if requested_action == "booking":
        await update.message.reply_text(
            "🚌 <b>የትራንስፖርት ማስያዣ</b>\n\n"
            "እባክዎ የሚፈልጉትን የጉዞ አገልግሎት ይምረጡ፦",
            reply_markup=booking_menu(),
            parse_mode="HTML",
        )
    else:
        await send_home_menu(update, context)
    return ConversationHandler.END


async def auto_register_group_member(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cm = update.chat_member
    if not cm or cm.chat.id != CHAT_ID:
        return

    if cm.new_chat_member.status in {
        ChatMemberStatus.MEMBER,
        ChatMemberStatus.ADMINISTRATOR,
        ChatMemberStatus.OWNER,
    }:
        user = cm.new_chat_member.user
        if not get_user(user.id):
            upsert_user(user.id, user.full_name)

        bot_user = await context.bot.get_me()
        welcome_markup = InlineKeyboardMarkup([
            [InlineKeyboardButton("🤖 ቦቱን ያስጀምሩ (/start)", url=f"https://t.me/{bot_user.username}?start=start")]
        ])

        try:
            await context.bot.send_message(
                chat_id=CHAT_ID,
                text=(
                    f"👋 ሰላም <a href='tg://user?id={user.id}'>{user.full_name}</a>!\n\n"
                    "እንኳን ወደ EBC Transport በደህና መጡ። የትራንስፖርት ቦታ ለማስያዝ "
                    "ከታች ያለውን ቁልፍ በመጫን ቦቱን ያስጀምሩ።"
                ),
                reply_markup=welcome_markup,
                parse_mode="HTML",
            )
        except Exception as exc:
            print(f"Welcome message notice: {exc}")


async def check_membership(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if not await is_group_member(update.effective_user.id, context):
        await query.answer("❌ እስካሁን Group አባል አይደሉም።", show_alert=True)
        return

    await query.edit_message_text(
        """
✅ GROUP MEMBERSHIP VERIFIED
━━━━━━━━━━━━━━━━━━━━━━
እንኳን ደህና መጡ!
የEBC Transport Bot አገልግሎት ለመጠቀም አሁን ይችላሉ።
""",
        reply_markup=bot_menu(),
    )


# ============================================================
# BOOKING TYPE MENU
# ============================================================

async def show_booking_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    try:
        await query.edit_message_text(
            "🚌 <b>የትራንስፖርት ማስያዣ</b>\n\n"
            "እባክዎ የሚፈልጉትን የጉዞ አገልግሎት ይምረጡ፦",
            reply_markup=booking_menu(),
            parse_mode="HTML",
        )
    except BadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise


# ============================================================
# GUEST BOOKINGS FLOW
# ============================================================

async def show_guest_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if not await is_group_member(update.effective_user.id, context):
        try:
            await query.edit_message_text(
                "❌ የGroup አባልነትዎ አልተረጋገጠም።",
                reply_markup=membership_keyboard(),
            )
        except BadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                raise
        return ConversationHandler.END

    if not booking_window_open():
        try:
            await query.edit_message_text(
                """
🌙 <b>የማስያዣ ጊዜ ተዘግቷል</b>
━━━━━━━━━━━━━━━━━━━━━━
የማስያዣ ሰዓት፦
🟢 ክፍት፦ 12:00 ጥዋት – 12:00 ምሽት
🔴 ዝግ፦ 12:00 ምሽት – 12:00 ጥዋት

እባክዎ በማስያዣ ሰዓት ውስጥ ይሞክሩ።
""",
                reply_markup=bot_menu(),
                parse_mode="HTML",
            )
        except BadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                raise
        return ConversationHandler.END

    try:
        await query.edit_message_text(
            "👥 <b>የተጋባዥ እንግዶች ማስያዣ</b>\n\n"
            "እባክዎ የእንግዳውን ሙሉ ስም ያስገቡ፦",
            parse_mode="HTML",
        )
    except BadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise
    context.user_data.clear()
    return GUEST_FULL_NAME


def guest_day_menu():
    today = current_datetime().date()
    tomorrow = today + timedelta(days=1)
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(f"📅 ዛሬ ({today.strftime('%d/%m/%Y')})", callback_data=f"GUEST_DATE_{today.isoformat()}"),
            InlineKeyboardButton(f"📅 ነገ ({tomorrow.strftime('%d/%m/%Y')})", callback_data=f"GUEST_DATE_{tomorrow.isoformat()}"),
        ],
        [InlineKeyboardButton("❌ ሰርዝ", callback_data="CANCEL")],
    ])


def guest_confirm_menu():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ CONFIRM", callback_data="GUEST_CONFIRM"),
            InlineKeyboardButton("❌ CANCEL", callback_data="CANCEL"),
        ]
    ])


def valid_time_string(value: str):
    try:
        parsed = datetime.strptime(value.strip(), "%H:%M").time()
        return parsed.strftime("%H:%M:%S")
    except ValueError:
        return None


async def guest_full_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    value = update.message.text.strip()
    if not value:
        await update.message.reply_text("❌ እባክዎ የእንግዳውን ሙሉ ስም ያስገቡ።")
        return GUEST_FULL_NAME
    context.user_data["guest_full_name"] = value
    await update.message.reply_text("📱 የእንግዳውን ስልክ ቁጥር ያስገቡ፦")
    return GUEST_PHONE


async def guest_phone(update: Update, context: ContextTypes.DEFAULT_TYPE):
    phone = update.message.contact.phone_number if update.message.contact else update.message.text.strip()
    phone = phone.replace(" ", "").replace("-", "")
    if len(phone) < 9:
        await update.message.reply_text("❌ እባክዎ ትክክለኛ ስልክ ቁጥር ያስገቡ።")
        return GUEST_PHONE
    context.user_data["guest_phone"] = phone
    await update.message.reply_text("📍 የመድረሻ ቦታ ያስገቡ፦")
    return GUEST_DESTINATION


async def guest_destination(update: Update, context: ContextTypes.DEFAULT_TYPE):
    value = update.message.text.strip()
    if not value:
        await update.message.reply_text("❌ የመድረሻ ቦታ ያስገቡ።")
        return GUEST_DESTINATION
    context.user_data["guest_destination"] = value
    await update.message.reply_text("📅 የጉዞ ቀን ይምረጡ፦", reply_markup=guest_day_menu())
    return GUEST_BOOKING_DAY


async def guest_booking_day(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    value = query.data.replace("GUEST_DATE_", "", 1)
    context.user_data["guest_booking_day"] = value
    await query.edit_message_text("⏰ የመድረሻ ሰዓት ያስገቡ (ለምሳሌ 08:30)፦")
    return GUEST_ARRIVAL_TIME


async def guest_arrival_time(update: Update, context: ContextTypes.DEFAULT_TYPE):
    value = valid_time_string(update.message.text)
    if not value:
        await update.message.reply_text("❌ የሰዓት ቅርጽ ትክክል አይደለም። ለምሳሌ 08:30 ያስገቡ።")
        return GUEST_ARRIVAL_TIME
    context.user_data["guest_arrival_time"] = value
    await update.message.reply_text("⏰ የመመለሻ ሰዓት ያስገቡ (ለምሳሌ 17:30)፦")
    return GUEST_RETURN_TIME


async def guest_return_time(update: Update, context: ContextTypes.DEFAULT_TYPE):
    value = valid_time_string(update.message.text)
    if not value:
        await update.message.reply_text("❌ የሰዓት ቅርጽ ትክክል አይደለም። ለምሳሌ 17:30 ያስገቡ።")
        return GUEST_RETURN_TIME
    context.user_data["guest_return_time"] = value
    d = context.user_data
    summary = (
        "👥 <b>የተጋባዥ እንግዶች ማስያዣ</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 ስም፦ <code>{d['guest_full_name']}</code>\n"
        f"📱 ስልክ፦ <code>{d['guest_phone']}</code>\n"
        f"📍 መድረሻ፦ <code>{d['guest_destination']}</code>\n"
        f"📅 ቀን፦ <code>{d['guest_booking_day']}</code>\n"
        f"⏰ የመድረሻ ሰዓት፦ <code>{d['guest_arrival_time'][:5]}</code>\n"
        f"⏰ የመመለሻ ሰዓት፦ <code>{d['guest_return_time'][:5]}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "እባክዎ ማስያዣውን ያረጋግጡ።"
    )
    await update.message.reply_text(summary, reply_markup=guest_confirm_menu(), parse_mode="HTML")
    return GUEST_CONFIRM


async def guest_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    d = context.user_data
    conn = get_db()
    cursor = conn.cursor()
    try:
        user_id = update.effective_user.id
        cursor.execute(
            "SELECT phone_number FROM users WHERE telegram_user_id = %s",
            (user_id,),
        )
        user = cursor.fetchone()
        user_phone_number = user.get("phone_number") if user else None

        cursor.execute(
            """
            INSERT INTO guest_bookings
            (telegram_user_id, full_name, phone_number, user_phone_number,
             destination, booking_day, arrival_time, return_time)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                user_id,
                d["guest_full_name"],
                d["guest_phone"],
                user_phone_number,
                d["guest_destination"],
                d["guest_booking_day"],
                d["guest_arrival_time"],
                d["guest_return_time"],
            ),
        )
        guest_id = cursor.lastrowid
    finally:
        cursor.close()
        conn.close()

    try:
        await context.bot.send_message(
            chat_id=CHAT_ID,
            text=(
                "👥 <b>አዲስ የተጋባዥ እንግዳ ማስያዣ</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🎫 መለያ፦ <code>#{guest_id}</code>\n"
                f"👤 ስም፦ <code>{d['guest_full_name']}</code>\n"
                f"📱 ስልክ፦ <code>{d['guest_phone']}</code>\n"
                f"📍 መድረሻ፦ <code>{d['guest_destination']}</code>\n"
                f"📅 ቀን፦ <code>{d['guest_booking_day']}</code>\n"
                f"⏰ መድረሻ ሰዓት፦ <code>{d['guest_arrival_time'][:5]}</code>\n"
                f"⏰ መመለሻ ሰዓት፦ <code>{d['guest_return_time'][:5]}</code>\n"
                "━━━━━━━━━━━━━━━━━━━━━━"
            ),
            parse_mode="HTML",
        )
    except Exception as exc:
        print(f"GUEST GROUP NOTIFICATION ERROR: {exc}")

    await query.edit_message_text(
        "✅ <b>የተጋባዥ እንግዳ ማስያዣ ተሳክቷል!</b>\n"
        f"🎫 የማስያዣ መለያ፦ <code>#{guest_id}</code>\n"
        f"👤 ስም፦ <code>{d['guest_full_name']}</code>\n"
        f"📱 ስልክ፦ <code>{d['guest_phone']}</code>\n"
        f"📍 መድረሻ፦ <code>{d['guest_destination']}</code>\n"
        f"📅 ቀን፦ <code>{d['guest_booking_day']}</code>\n"
        f"⏰ መድረሻ፦ <code>{d['guest_arrival_time'][:5]}</code>\n"
        f"⏰ መመለሻ፦ <code>{d['guest_return_time'][:5]}</code>",
        reply_markup=bot_menu(),
        parse_mode="HTML",
    )
    context.user_data.clear()
    return ConversationHandler.END


# ============================================================
# STANDARD BOOKING CONVERSATION FLOW
# ============================================================

async def book_transport(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "BOOK_NIGHT":
        service_type = "አምሺ"
    elif query.data == "BOOK_MORNING":
        service_type = "ማልዳ ገቢ"
    else:
        service_type = "መደበኛ"

    if query.message.chat.type != "private":
        bot_user = await context.bot.get_me()
        await query.edit_message_text(
            "🔒 ቦታ ማስያዝ የሚቻለው በቦቱ የግል ውይይት ውስጥ ብቻ ነው።",
            reply_markup=InlineKeyboardMarkup(
                [[
                    InlineKeyboardButton("🚌 ወደ የግል ውይይት ይሂዱ", url=f"https://t.me/{bot_user.username}?start=start")
                ]]
            ),
        )
        return ConversationHandler.END

    if not await is_group_member(update.effective_user.id, context):
        await query.edit_message_text(
            "❌ የGroup አባልነትዎ አልተረጋገጠም።",
            reply_markup=membership_keyboard(),
        )
        return ConversationHandler.END

    if not booking_window_open():
        await query.edit_message_text(
            """
🌙 <b>የማስያዣ ጊዜ ተዘግቷል</b>
━━━━━━━━━━━━━━━━━━━━━━
የማስያዣ ሰዓት፦
🟢 ክፍት፦ 12:00 ጥዋት – 12:00 ምሽት
🔴 ዝግ፦ 12:00 ምሽት – 12:00 ጥዋት

እባክዎ በማስያዣ ሰዓት ውስጥ ይሞክሩ።
""",
            reply_markup=bot_menu(),
            parse_mode="HTML"
        )
        return ConversationHandler.END

    user = get_user(update.effective_user.id)
    if not user or not user.get("phone_number"):
        await query.edit_message_text(
            "❌ መጀመሪያ /start በማለት ምዝገባዎን ያጠናቅቁ።",
            reply_markup=bot_menu(),
        )
        return ConversationHandler.END

    context.user_data.clear()
    context.user_data["telegram_user_id"] = update.effective_user.id
    context.user_data["service_type"] = service_type

    await query.edit_message_text(
        f"""
🚌 <b>አዲስ የትራንስፖርት ማስያዣ ({service_type})</b>
━━━━━━━━━━━━━━━━━━━━━━
👤 እባክዎ የተሳፋሪ ሙሉ ስም ያስገቡ።
""",
        parse_mode="HTML"
    )
    return FULL_NAME


async def get_full_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    if not name:
        await update.message.reply_text("❌ እባክዎ የተሳፋሪ ሙሉ ስም ያስገቡ።")
        return FULL_NAME

    context.user_data["full_name"] = name
    context.user_data["employee_name"] = name
    service_type = context.user_data.get("service_type", "መደበኛ")

    if service_type == "ማልዳ ገቢ":
        prompt = (
            "📱 <b>እባክዎ የተሳፋሪውን ስልክ ቁጥር ያስገቡ፦</b>\n"
            "<i>(ሾፌሩ ጠዋት ሲመጣ የሚደውልበት ስልክ ቁጥር)</i>"
        )
        await update.message.reply_text(prompt, parse_mode="HTML")
        return PHONE_NUMBER
    else:
        context.user_data["phone_number"] = None
        await update.message.reply_text("🏢 የሚሰሩበትን የሥራ ክፍል ያስገቡ።")
        return DEPARTMENT


async def get_phone_number_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.contact:
        phone = update.message.contact.phone_number
    else:
        phone = update.message.text.strip()

    clean_phone = phone.replace(" ", "").replace("-", "")
    if len(clean_phone) < 9:
        await update.message.reply_text("❌ እባክዎ ትክክለኛ ስልክ ቁጥር ያስገቡ፦")
        return PHONE_NUMBER

    context.user_data["phone_number"] = clean_phone
    await update.message.reply_text("🏢 የሚሰሩበትን የሥራ ክፍል ያስገቡ።")
    return DEPARTMENT


async def get_department(update: Update, context: ContextTypes.DEFAULT_TYPE):
    dept = update.message.text.strip()
    if not dept:
        await update.message.reply_text("❌ እባክዎ የሚሰሩበትን የሥራ ክፍል ያስገቡ።")
        return DEPARTMENT

    context.user_data["department"] = dept
    
    destinations = get_destinations()
    if not destinations:
        await update.message.reply_text("❌ በዳታቤዙ ውስጥ ንቁ የሆነ መድረሻ አልተገኘም።")
        return ConversationHandler.END

    text, markup = destinations_view(page=0)
    await update.message.reply_text(
        text,
        reply_markup=markup,
        parse_mode="HTML"
    )
    return DESTINATION


async def paginate_destinations(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    page = int(query.data.replace("DESTPAGE_", ""))
    text, markup = destinations_view(page=page)
    await query.edit_message_text(text=text, reply_markup=markup, parse_mode="HTML")
    return DESTINATION


async def noop_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    return DESTINATION


async def select_destination(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    destination_id = int(query.data.replace("DEST_", ""))
    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "SELECT id, destination_name FROM destinations WHERE id=%s AND is_active=TRUE",
            (destination_id,),
        )
        row = cursor.fetchone()
    finally:
        cursor.close()
        conn.close()

    if not row:
        await query.edit_message_text("❌ የተመረጠው መድረሻ በዳታቤዙ ውስጥ አልተገኘም።")
        return ConversationHandler.END

    context.user_data["destination_id"] = row["id"]
    context.user_data["destination_name"] = row["destination_name"]

    service_type = context.user_data.get("service_type", "መደበኛ")
    today = current_datetime().date()

    if service_type == "ማልዳ ገቢ":
        tomorrow = today + timedelta(days=1)
        date_keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(f"📅 ዛሬ ({today.strftime('%d/%m/%Y')})", callback_data=f"DATE_{today.isoformat()}"),
                InlineKeyboardButton(f"📅 ነገ ({tomorrow.strftime('%d/%m/%Y')})", callback_data=f"DATE_{tomorrow.isoformat()}"),
            ],
            [InlineKeyboardButton("❌ ሰርዝ (CANCEL)", callback_data="CANCEL")],
        ])

        await query.edit_message_text(
            f"📍 <b>የተመረጠው መድረሻ፦</b>\n<code>{row['destination_name']}</code>\n\n"
            f"🏷 የአገልግሎት ዓይነት፦ <b>{service_type}</b>\n\n"
            f"📅 <b>እባክዎ የጉዞ ቀን ይምረጡ (ዛሬ ወይስ ነገ)፦</b>",
            reply_markup=date_keyboard,
            parse_mode="HTML"
        )
        return TRAVEL_DATE

    context.user_data["travel_date"] = today.isoformat()
    await query.edit_message_text(
        f"📍 <b>የተመረጠው መድረሻ፦</b>\n<code>{row['destination_name']}</code>\n\n"
        f"🏷 የአገልግሎት ዓይነት፦ <b>{service_type}</b>\n"
        f"📅 የጉዞ ቀን፦ <code>ዛሬ ({today.strftime('%d/%m/%Y')})</code>\n\n"
        f"⏰ የጉዞ ሰዓት ይምረጡ፦",
        reply_markup=travel_times_keyboard(service_type),
        parse_mode="HTML"
    )
    return TRAVEL_TIME


async def select_travel_date(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    date_str = query.data.replace("DATE_", "")
    context.user_data["travel_date"] = date_str

    today = current_datetime().date()
    selected_date = date.fromisoformat(date_str)
    date_label = f"ዛሬ ({selected_date.strftime('%d/%m/%Y')})" if selected_date == today else f"ነገ ({selected_date.strftime('%d/%m/%Y')})"

    service_type = context.user_data.get("service_type", "መደበኛ")
    dest_name = context.user_data.get("destination_name", "")

    await query.edit_message_text(
        f"📍 <b>የተመረጠው መድረሻ፦</b>\n<code>{dest_name}</code>\n"
        f"🏷 የአገልግሎት ዓይነት፦ <b>{service_type}</b>\n"
        f"📅 የጉዞ ቀን፦ <b>{date_label}</b>\n\n"
        f"⏰ የጉዞ ሰዓት ይምረጡ፦",
        reply_markup=travel_times_keyboard(service_type),
        parse_mode="HTML"
    )
    return TRAVEL_TIME


async def select_travel_time(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    time_id = int(query.data.replace("TIME_", ""))
    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "SELECT id, travel_time FROM travel_time WHERE id=%s AND is_active=TRUE",
            (time_id,),
        )
        row = cursor.fetchone()
    finally:
        cursor.close()
        conn.close()

    if not row:
        await query.edit_message_text("❌ የጉዞ ሰዓት በዳታቤዙ ውስጥ አልተገኘም።")
        return ConversationHandler.END

    context.user_data["travel_time_id"] = row["id"]
    context.user_data["travel_time_name"] = row["travel_time"]
    context.user_data["passengers"] = 1

    return await show_summary(update, context)


async def show_summary(update: Update, context: ContextTypes.DEFAULT_TYPE):
    data = context.user_data
    travel_date_obj = date.fromisoformat(data["travel_date"])
    service_type = data.get("service_type", "መደበኛ")

    today = current_datetime().date()
    if travel_date_obj == today:
        date_display = f"ዛሬ ({travel_date_obj.strftime('%d/%m/%Y')})"
    elif travel_date_obj == today + timedelta(days=1):
        date_display = f"ነገ ({travel_date_obj.strftime('%d/%m/%Y')})"
    else:
        date_display = travel_date_obj.strftime('%d/%m/%Y')

    phone_line = ""
    if service_type == "ማልዳ ገቢ" and data.get("phone_number"):
        phone_line = f"📱 <b>ስልክ ቁጥር</b>       ፦ <code>{data['phone_number']}</code>\n"

    text = f"""
📋 <b>የማስያዣ ማረጋገጫ (CHECK)</b>
━━━━━━━━━━━━━━━━━━━━━━
🏷 <b>አገልግሎት ዓይነት</b> ፦ <code>{service_type}</code>
👤 <b>የተሳፋሪ ሙሉ ስም</b> ፦ <code>{data['full_name']}</code>
{phone_line}🏢 <b>የሥራ ክፍል</b>       ፦ <code>{data['department']}</code>
📍 <b>መድረሻ መስመር</b>     ፦ <b>{data['destination_name']}</b>
📅 <b>የጉዞ ቀን</b>         ፦ <b>{date_display}</b>
⏰ <b>የጉዞ ሰዓት</b>       ፦ <code>{data['travel_time_name']}</code>
👥 <b>ተሳፋሪ</b>           ፦ <code>{data['passengers']} ሰው</code>
━━━━━━━━━━━━━━━━━━━━━━
"""
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ CONFIRM (አረጋግጥ)", callback_data="CONFIRM")],
        [InlineKeyboardButton("❌ CANCEL (ሰርዝ)", callback_data="CANCEL")],
    ])

    if update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=keyboard, parse_mode="HTML")
    else:
        await update.message.reply_text(text, reply_markup=keyboard, parse_mode="HTML")
    return CONFIRM


async def confirm_booking(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    data = context.user_data
    telegram_user_id = update.effective_user.id
    travel_date_str = data["travel_date"]
    travel_time_id = data["travel_time_id"]
    service_type = data.get("service_type", "መደበኛ")
    phone_number = data.get("phone_number") if service_type == "ማልዳ ገቢ" else None

    conn = get_db()
    cursor = conn.cursor()
    try:
        booking_time_str = current_datetime().strftime("%Y-%m-%d %H:%M:%S")

        cursor.execute(
            """
            INSERT INTO bookings (
                telegram_user_id,
                service_type,
                full_name,
                phone_number,
                department,
                employee_name,
                destination_id,
                travel_time_id,
                travel_date,
                passengers,
                booking_time
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                telegram_user_id,
                service_type,
                data["full_name"],
                phone_number,
                data["department"],
                data["full_name"],
                data["destination_id"],
                travel_time_id,
                travel_date_str,
                data["passengers"],
                booking_time_str,
            ),
        )
        booking_id = cursor.lastrowid
    finally:
        cursor.close()
        conn.close()

    try:
        await send_booking_notification(context, booking_id, data, booking_time_str)
    except Exception as exc:
        print(f"GROUP NOTIFICATION ERROR: {exc}")

    travel_date_obj = date.fromisoformat(travel_date_str)
    today = current_datetime().date()
    if travel_date_obj == today:
        date_display = f"ዛሬ ({travel_date_obj.strftime('%d/%m/%Y')})"
    elif travel_date_obj == today + timedelta(days=1):
        date_display = f"ነገ ({travel_date_obj.strftime('%d/%m/%Y')})"
    else:
        date_display = travel_date_obj.strftime('%d/%m/%Y')

    phone_line = ""
    if service_type == "ማልዳ ገቢ" and phone_number:
        phone_line = f"📱 <b>ስልክ ቁጥር</b>       ፦ <code>{phone_number}</code>\n"

    bot_confirmation_text = f"""
✅ <b>ማስያዣዎ በተሳካ ሁኔታ ተጠናቋል!</b>
━━━━━━━━━━━━━━━━━━━━━━
🎫 <b>የማስያዣ መለያ</b>     ፦ <code>#{booking_id}</code>
🏷 <b>አገልግሎት ዓይነት</b> ፦ <code>{service_type}</code>
👤 <b>የተሳፋሪ ሙሉ ስም</b> ፦ <code>{data['full_name']}</code>
{phone_line}🏢 <b>የሥራ ክፍል</b>       ፦ <code>{data['department']}</code>
📍 <b>መድረሻ መስመር</b>     ፦ <b>{data['destination_name']}</b>
📅 <b>የጉዞ ቀን</b>         ፦ <b>{date_display}</b>
⏰ <b>የጉዞ ሰዓት</b>       ፦ <code>{data['travel_time_name']}</code>
👥 <b>ተሳፋሪ</b>           ፦ <code>{data['passengers']} ሰው</code>
━━━━━━━━━━━━━━━━━━━━━━
🕐 <i>የተመዘገበበት ሰዓት ፦ {booking_time_str}</i>
"""

    context.user_data.clear()
    await query.edit_message_text(
        bot_confirmation_text,
        reply_markup=bot_menu(),
        parse_mode="HTML"
    )
    return ConversationHandler.END


async def send_booking_notification(
    context: ContextTypes.DEFAULT_TYPE,
    booking_id: int,
    data: dict,
    booking_time: str,
):
    travel_date_obj = date.fromisoformat(data["travel_date"])
    service_type = data.get("service_type", "መደበኛ")
    
    today = current_datetime().date()
    if travel_date_obj == today:
        date_display = f"ዛሬ ({travel_date_obj.strftime('%d/%m/%Y')})"
    elif travel_date_obj == today + timedelta(days=1):
        date_display = f"ነገ ({travel_date_obj.strftime('%d/%m/%Y')})"
    else:
        date_display = travel_date_obj.strftime('%d/%m/%Y')

    phone_line = ""
    if service_type == "ማልዳ ገቢ" and data.get("phone_number"):
        phone_line = f"📱 <b>ስልክ ቁጥር</b>       ፦ <code>{data['phone_number']}</code>\n"
    
    text = f"""
🚍 <b>ኢቢሲ ትራንስፖርት | አዲስ ማስያዣ ({service_type})</b>
━━━━━━━━━━━━━━━━━━━━━━
🎫 <b>የማስያዣ መለያ</b>     ፦ <code>#{booking_id}</code>
👤 <b>የተሳፋሪ ሙሉ ስም</b> ፦ <code>{data['full_name']}</code>
{phone_line}🏢 <b>የሥራ ክፍል</b>       ፦ <code>{data['department']}</code>
📍 <b>መድረሻ መስመር</b>     ፦ <b>{data['destination_name']}</b>
📅 <b>የጉዞ ቀን</b>         ፦ <b>{date_display}</b>
⏰ <b>የጉዞ ሰዓት</b>       ፦ <code>{data['travel_time_name']}</code>
👥 <b>ተሳፋሪ</b>           ፦ <code>{data['passengers']} ሰው</code>
━━━━━━━━━━━━━━━━━━━━━━
🕐 <i>የተመዘገበበት ሰዓት ፦ {booking_time}</i>
⏳ <i>ይህ መልዕክት ከ1 ቀን በኋላ ይጠፋል (Auto-clears in 1 day)</i>
"""
    sent_msg = await context.bot.send_message(
        chat_id=CHAT_ID, 
        text=text, 
        parse_mode="HTML"
    )

    context.job_queue.run_once(
        delete_message_job,
        when=86400,
        data={"chat_id": CHAT_ID, "message_id": sent_msg.message_id}
    )


async def cancel_booking(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query:
        await query.answer()
        context.user_data.clear()
        await query.edit_message_text(
            "❌ ማስያዣው ተሰርዟል።",
            reply_markup=bot_menu(),
        )
    elif update.message:
        context.user_data.clear()
        await update.message.reply_text(
            "❌ ማስያዣው ተሰርዟል።",
            reply_markup=bot_menu(),
        )
    return ConversationHandler.END


# ============================================================
# MY BOOKINGS & PROFILE HELPERS
# ============================================================

async def show_my_bookings_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user_name = update.effective_user.full_name

    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            SELECT
                b.id,
                b.service_type,
                b.full_name,
                b.phone_number,
                b.department,
                d.destination_name,
                t.travel_time,
                b.travel_date,
                b.passengers,
                b.booking_time
            FROM bookings b
            LEFT JOIN destinations d ON b.destination_id = d.id
            LEFT JOIN travel_time t ON b.travel_time_id = t.id
            WHERE b.telegram_user_id = %s
               OR (b.telegram_user_id IS NULL AND b.full_name = %s)
            ORDER BY b.id DESC
            LIMIT 10
            """,
            (user_id, user_name),
        )
        rows = cursor.fetchall()
    finally:
        cursor.close()
        conn.close()

    if not rows:
        await update.effective_message.reply_text(
            "📋 እስካሁን ያስያዙት የትራንስፖርት መዝገብ የለም።",
            reply_markup=bot_menu(),
        )
        return

    text = "📋 <b>የእኔ ማስያዣዎች</b>\n━━━━━━━━━━━━━━━━━━━━━━\n"
    for row in rows:
        phone_str = f"📱 <b>ስልክ ቁጥር</b>     ፦ <code>{row['phone_number']}</code>\n" if row.get('phone_number') else ""
        text += f"""
🎫 <b>መለያ</b>         ፦ <code>#{row['id']}</code> ({row.get('service_type', 'መደበኛ')})
👤 <b>የተሳፋሪ ሙሉ ስም</b> ፦ <code>{row['full_name']}</code>
{phone_str}🏢 <b>የሥራ ክፍል</b>     ፦ <code>{row['department']}</code>
📍 <b>መድረሻ</b>       ፦ <b>{row['destination_name'] or '-'}</b>
📅 <b>ቀን</b>           ፦ <code>{row['travel_date'] or '-'}</code>
⏰ <b>ሰዓት</b>         ፦ <code>{row['travel_time'] or '-'}</code>
👥 <b>ተሳፋሪ</b>       ፦ <code>{row['passengers']} ሰው</code>
━━━━━━━━━━━━━━━━━━━━━━
"""
    await update.effective_message.reply_text(text, reply_markup=bot_menu(), parse_mode="HTML")


async def show_my_profile_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user(update.effective_user.id)
    if not user:
        await update.effective_message.reply_text("❌ እባክዎ መጀመሪያ በ /start ይመዝገቡ።")
        return

    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            SELECT department FROM bookings
            WHERE telegram_user_id = %s
            ORDER BY id DESC LIMIT 1
            """,
            (update.effective_user.id,),
        )
        dept_row = cursor.fetchone()

        cursor.execute(
            """
            SELECT COUNT(*) AS total
            FROM bookings
            WHERE telegram_user_id = %s
            """,
            (update.effective_user.id,),
        )
        count_row = cursor.fetchone()
    finally:
        cursor.close()
        conn.close()

    dept = dept_row["department"] if dept_row else "ያልተመዘገበ"
    total = count_row["total"] if count_row else 0
    username = f"@{update.effective_user.username}" if update.effective_user.username else "የለም"

    text = f"""
👤 <b>የእኔ መገለጫ</b>
━━━━━━━━━━━━━━━━━━━━━━
👤 <b>የተሳፋሪ ሙሉ ስም</b> ፦ <code>{user['full_name']}</code>
📱 <b>ስልክ</b>          ፦ <code>{user['phone_number'] or '-'}</code>
🔹 <b>Telegram</b>     ፦ <code>{username}</code>
🏢 <b>የሥራ ክፍል</b>     ፦ <code>{dept}</code>
📋 <b>ጠቅላላ ጉዞ</b>     ፦ <code>{total}</code>
━━━━━━━━━━━━━━━━━━━━━━
"""
    await update.effective_message.reply_text(text, reply_markup=bot_menu(), parse_mode="HTML")


async def show_help_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        """
ℹ️ <b>የEBC ትራንስፖርት አገልግሎት መመሪያ</b>
━━━━━━━━━━━━━━━━━━━━━━

1️⃣ /start በማለት ይጀምሩ።
2️⃣ የGroup አባልነትዎን ያረጋግጡና ስልክዎን ያጋሩ።
3️⃣ አገልግሎት ይምረጡ፦ 
4️⃣ የተሳፋሪ ሙሉ ስም → የሥራ ክፍል → መድረሻ → የጉዞ ቀን (ዛሬ / ነገ) → ሰዓት ይምረጡ።
5️⃣ "✅ CONFIRM" ሲጫኑ ጥያቄዎ ወዲያውኑ ይመዘገባል።

⏰ <b>የማስያዣ ሰዓት፦</b>
🟢 ክፍት፦ 12:00 ጥዋት – 12:00 ምሽት
🔴 ዝግ፦ 12:00 ምሽት – 12:00 ጥዋት
""",
        reply_markup=bot_menu(),
        parse_mode="HTML"
    )


# ============================================================
# GROUP PERMISSIONS MANAGEMENT & ADMIN COMMANDS
# ============================================================

def open_permissions():
    return ChatPermissions(
        can_send_messages=True,
        can_send_audios=True,
        can_send_documents=True,
        can_send_photos=True,
        can_send_videos=True,
        can_send_video_notes=True,
        can_send_voice_notes=True,
        can_send_polls=True,
        can_send_other_messages=True,
        can_add_web_page_previews=True,
    )


def closed_permissions():
    return ChatPermissions(
        can_send_messages=False,
    )


async def open_group(context: ContextTypes.DEFAULT_TYPE, target_chat_id: int = CHAT_ID, notify: bool = True):
    await context.bot.set_chat_permissions(
        chat_id=target_chat_id,
        permissions=open_permissions(),
        use_independent_chat_permissions=True,
    )
    if notify:
        bot_user = await context.bot.get_me()
        keyboard = group_menu(bot_user.username)

        msg = await context.bot.send_message(
            chat_id=target_chat_id,
            text=(
                "🟢 <b>የትራንስፖርት ቡድኑ ተከፍቷል!</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "👋 <b>እንኳን ወደ ኢቢሲ ትራንስፖርት አገልግሎት በደህና መጡ!</b>\n\n"
                "⏰ <b>የማስያዣ ሰዓት፦</b> 12:00 ጥዋት – 12:00 ምሽት\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "👇 ቦታ ለማስያዝ ከታች ያለውን <b>'ቡኪ ያድርጉ'</b> የሚለውን ይጫኑ፦"
            ),
            reply_markup=keyboard,
            parse_mode="HTML",
        )
        try:
            await context.bot.pin_chat_message(chat_id=target_chat_id, message_id=msg.message_id)
        except Exception as exc:
            print(f"Pin message notice: {exc}")


async def close_group(context: ContextTypes.DEFAULT_TYPE, target_chat_id: int = CHAT_ID, notify: bool = True):
    await context.bot.set_chat_permissions(
        chat_id=target_chat_id,
        permissions=closed_permissions(),
        use_independent_chat_permissions=True,
    )
    if notify:
        await context.bot.send_message(
            chat_id=target_chat_id,
            text=(
                "🔴 <b>የትራንስፖርት ቡድኑ ተዘግቷል</b>\n\n"
                "⏰ <b>የማስያዣ ጊዜ፦</b> 12:00 ምሽት – 12:00 ጥዋት\n\n"
                "አባላት መልዕክት መላክ አይችሉም።\n\n"
                "👨‍💼 አስተዳዳሪዎች አሁንም ቡድኑን ማስተዳደር ይችላሉ።"
            ),
            parse_mode="HTML",
        )


async def check_admin(update: Update, context: ContextTypes.DEFAULT_TYPE, target_chat_id: int) -> bool:
    if update.message and update.message.sender_chat and update.message.sender_chat.id == target_chat_id:
        return True

    user = update.effective_user
    if not user:
        return False

    try:
        member = await context.bot.get_chat_member(chat_id=target_chat_id, user_id=user.id)
        return member.status in {ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER}
    except Exception as exc:
        print(f"ADMIN CHECK ERROR: {exc}")
        return False


async def open_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    target_chat_id = update.effective_chat.id if update.effective_chat.type in ("group", "supergroup") else CHAT_ID

    if not await check_admin(update, context, target_chat_id):
        await update.message.reply_text("❌ ይህ አገልግሎት ለአስተዳዳሪዎች ብቻ ነው።")
        return

    try:
        await open_group(context, target_chat_id=target_chat_id, notify=True)
        if update.effective_chat.id != target_chat_id:
            await update.message.reply_text("🟢 ቡድኑ በተሳካ ሁኔታ ተከፍቷል።")
    except Forbidden:
        await update.message.reply_text(
            "❌ <b>ስህተት</b>፦ ቦቱ በግሩፑ ውስጥ የ'Restrict Members' የአድሚን ፍቃድ የለውም።",
            parse_mode="HTML"
        )
    except BadRequest as exc:
        await update.message.reply_text(f"❌ <b>የቴሌግራም ስህተት</b>፦ {exc.message}", parse_mode="HTML")
    except Exception as exc:
        print(f"OPEN COMMAND ERROR: {exc}")
        await update.message.reply_text(f"❌ ያልታሰበ ስህተት ተከስቷል፦ {exc}")


async def close_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    target_chat_id = update.effective_chat.id if update.effective_chat.type in ("group", "supergroup") else CHAT_ID

    if not await check_admin(update, context, target_chat_id):
        await update.message.reply_text("❌ ይህ አገልግሎት ለአስተዳዳሪዎች ብቻ ነው።")
        return

    try:
        await close_group(context, target_chat_id=target_chat_id, notify=True)
        if update.effective_chat.id != target_chat_id:
            await update.message.reply_text("🔴 ቡድኑ በተሳካ ሁኔታ ተዘግቷል።")
    except Forbidden:
        await update.message.reply_text(
            "❌ <b>ስህተት</b>፦ ቦቱ በግሩፑ ውስጥ የ'Restrict Members' የአድሚን ፍቃድ የለውም።",
            parse_mode="HTML"
        )
    except BadRequest as exc:
        await update.message.reply_text(f"❌ <b>የቴሌግራም ስህተት</b>፦ {exc.message}", parse_mode="HTML")
    except Exception as exc:
        print(f"CLOSE COMMAND ERROR: {exc}")
        await update.message.reply_text(f"❌ ያልታሰበ ስህተት ተከስቷል፦ {exc}")


async def send_menu_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    target_chat_id = CHAT_ID
    if not await check_admin(update, context, target_chat_id):
        await update.message.reply_text("❌ ይህ ለአስተዳዳሪዎች ብቻ ነው።")
        return

    bot_user = await context.bot.get_me()
    keyboard = group_menu(bot_user.username)

    await context.bot.send_message(
        chat_id=target_chat_id,
        text=group_menu_text(),
        reply_markup=keyboard,
        parse_mode="HTML"
    )
    if update.effective_chat.type == "private":
        await update.message.reply_text("✅ የመነሻ ሜኑ ወደ ግሩፑ ተልኳል።")


async def post_open_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    chat = update.effective_chat
    if message is None or chat is None:
        return

    if chat.type not in ("group", "supergroup"):
        await message.reply_text("❌ Run /postopen in the transport group.")
        return

    if not await check_admin(update, context, chat.id):
        await message.reply_text("❌ Only group administrators can post this button.")
        return

    keyboard = ReplyKeyboardMarkup(
        [[KeyboardButton("Open Achawach")]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await message.reply_text(
        "🚌 EBC Transport\nTap Open Achawach to access the booking menu.",
        reply_markup=keyboard,
    )


async def test_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    bot = await context.bot.get_me()
    chat = await context.bot.get_chat(CHAT_ID)
    await update.message.reply_text(
        f"""
✅ BOT CONNECTION OK
━━━━━━━━━━━━━━━━━━━━━━
🤖 ቦት፦ @{bot.username}
🆔 ቦት መለያ፦ {bot.id}
👥 ግሩፕ፦ {chat.title}
🆔 የግሩፕ መለያ፦ {chat.id}
🇪🇹 ሰዓት፦ {current_datetime().strftime('%Y-%m-%d %H:%M:%S')}
🟢 ክፍት ሰዓት፦ 12:00 ጥዋት – 12:00 ምሽት
🔴 ዝግ ሰዓት፦ 12:00 ምሽት – 12:00 ጥዋት
━━━━━━━━━━━━━━━━━━━━━━
"""
    )


async def id_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    await update.message.reply_text(
        f"Chat ID: {chat.id}\nChat type: {chat.type}"
    )


async def transport_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    bot_info = await context.bot.get_me()
    if update.effective_chat.type in ("group", "supergroup"):
        await update.message.reply_text(
            group_menu_text(),
            reply_markup=group_menu(bot_info.username),
            parse_mode="HTML"
        )
        return

    if not await is_group_member(update.effective_user.id, context):
        await update.message.reply_text(
            "❌ ይህን አገልግሎት ለመጠቀም መጀመሪያ የEBC Transport Group አባል መሆን አለብዎት።",
            reply_markup=membership_keyboard(),
        )
        return

    await send_home_menu(update, context)


# ============================================================
# SCHEDULED JOBS (DAILY OPEN/CLOSE & 2-MIN REPEATING MENU)
# ============================================================

async def scheduled_open(context: ContextTypes.DEFAULT_TYPE):
    try:
        await open_group(context, notify=True)
    except Exception as exc:
        print(f"OPEN ERROR: {exc}")


async def scheduled_close(context: ContextTypes.DEFAULT_TYPE):
    try:
        await close_group(context, notify=True)
    except Exception as exc:
        print(f"CLOSE ERROR: {exc}")


async def auto_send_menu_job(context: ContextTypes.DEFAULT_TYPE):
    """
    Replaces the previous group menu with a fresh one on each run.
    """
    previous_msg_id = context.bot_data.get("last_auto_menu_msg_id")
    if previous_msg_id is None:
        try:
            with open(AUTO_MENU_STATE_PATH, encoding="ascii") as state_file:
                previous_msg_id = int(state_file.read().strip())
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            print(f"AUTO-SEND MENU STATE ERROR: {exc}")
            return

    if previous_msg_id is not None:
        try:
            await context.bot.delete_message(
                chat_id=CHAT_ID,
                message_id=previous_msg_id,
            )
        except BadRequest as exc:
            error_text = str(exc).lower()
            if "message to delete not found" not in error_text:
                print(f"AUTO-DELETE MENU ERROR: {exc}")
                return
        except TelegramError as exc:
            print(f"AUTO-DELETE MENU ERROR: {exc}")
            return

    try:
        bot_user = await context.bot.get_me()
        sent_msg = await context.bot.send_message(
            chat_id=CHAT_ID,
            text=group_menu_text(),
            reply_markup=group_menu(bot_user.username),
            parse_mode="HTML",
        )
        context.bot_data["last_auto_menu_msg_id"] = sent_msg.message_id
        temporary_state_path = f"{AUTO_MENU_STATE_PATH}.tmp"
        with open(temporary_state_path, "w", encoding="ascii") as state_file:
            state_file.write(str(sent_msg.message_id))
        os.replace(temporary_state_path, AUTO_MENU_STATE_PATH)
    except (OSError, TelegramError) as exc:
        print(f"AUTO-SEND 2 MIN JOB ERROR: {exc}")


async def post_init(application: Application):
    try:
        await application.bot.set_my_commands([])
    except TelegramError as exc:
        print(f"BOT COMMAND RESET ERROR: {exc}")

    try:
        if booking_window_open():
            await application.bot.set_chat_permissions(
                CHAT_ID, 
                open_permissions(),
                use_independent_chat_permissions=True,
            )
        else:
            await application.bot.set_chat_permissions(
                CHAT_ID, 
                closed_permissions(),
                use_independent_chat_permissions=True,
            )
    except Forbidden:
        print("STARTUP SYNC ERROR: Bot must be a group administrator with permission to manage chat permissions.")
    except Exception as exc:
        print(f"STARTUP SYNC ERROR: {exc}")


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    error = context.error
    print(f"BOT ERROR: {error}")
    if isinstance(error, Conflict):
        # Another bot instance is (or was) polling with this token. Retrying can
        # never succeed, so stop instead of spamming this error forever.
        # `stop_running` is synchronous, so it is safe to call from here.
        context.application.stop_running()


# ============================================================
# MAIN
# ============================================================

def main():
    if not BOT_TOKEN:
        print("❌ Error: BOT_TOKEN environment variable is not set.")
        return

    # Telegram only allows one getUpdates poller per token, so make sure that
    # this instance is the only one running before doing anything else.
    # The lock is held until this process exits (the OS releases it then).
    lock_fd = acquire_instance_lock()
    if lock_fd is None:
        print("❌ Error: Another bot instance is already running.")
        return

    try:
        try:
            init_database()
        except Exception as exc:
            print(f"❌ DATABASE ERROR: {exc}")
            return
        run_bot()
    finally:
        release_instance_lock(lock_fd)


async def open_achawach(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Remove the old reply keyboard and open the current menu."""
    message = update.effective_message
    if message is not None:
        removal_message = await message.reply_text(
            "✅",
            reply_markup=ReplyKeyboardRemove(),
        )
        try:
            await context.bot.delete_message(
                chat_id=removal_message.chat_id,
                message_id=removal_message.message_id,
            )
        except TelegramError as exc:
            print(f"REPLY KEYBOARD REMOVAL CLEANUP ERROR: {exc}")
    return await start(update, context)


async def reopen_home_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    try:
        await query.edit_message_text(
            home_text(),
            reply_markup=bot_menu(),
            parse_mode="HTML",
        )
    except BadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise


def run_bot():
    application = (
        Application.builder()
        .bot(AutoDeleteBot(BOT_TOKEN))
        .post_init(post_init)
        .build()
    )

    # Run before conversation handlers so every incoming message is scheduled
    # for deletion without interrupting the normal message-processing flow.
    application.add_handler(
        MessageHandler(filters.ALL, schedule_incoming_message_deletion),
        group=-1,
    )

    # 1. Registration Handler
    registration_conv = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            REG_FULL_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, registration_full_name)
            ],
            REG_PHONE: [
                MessageHandler(filters.CONTACT | (filters.TEXT & ~filters.COMMAND), registration_phone)
            ],
        },
        fallbacks=[
            CommandHandler("start", start),
            MessageHandler(filters.Regex(r"^(🚀 አዲስ ጅምር|🚀 Open Achawach)$"), open_achawach),
        ],
        allow_reentry=True,
    )
    application.add_handler(registration_conv)

    # 2. Main-menu callbacks
    application.add_handler(
        CallbackQueryHandler(show_booking_menu, pattern=r"^booking$")
    )
    application.add_handler(
        CallbackQueryHandler(reopen_home_menu, pattern=r"^home_menu$")
    )

    # 3. Guest Booking Conversation Handler
    guest_booking_conv = ConversationHandler(
        entry_points=[CallbackQueryHandler(show_guest_menu, pattern=r"^BOOK_GUEST$")],
        states={
            GUEST_FULL_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, guest_full_name)],
            GUEST_PHONE: [MessageHandler(filters.TEXT | filters.CONTACT, guest_phone)],
            GUEST_DESTINATION: [MessageHandler(filters.TEXT & ~filters.COMMAND, guest_destination)],
            GUEST_BOOKING_DAY: [CallbackQueryHandler(guest_booking_day, pattern=r"^GUEST_DATE_\d{4}-\d{2}-\d{2}$")],
            GUEST_ARRIVAL_TIME: [MessageHandler(filters.TEXT & ~filters.COMMAND, guest_arrival_time)],
            GUEST_RETURN_TIME: [MessageHandler(filters.TEXT & ~filters.COMMAND, guest_return_time)],
            GUEST_CONFIRM: [
                CallbackQueryHandler(guest_confirm, pattern=r"^GUEST_CONFIRM$"),
                CallbackQueryHandler(cancel_booking, pattern=r"^CANCEL$"),
            ],
        },
        fallbacks=[
            CallbackQueryHandler(cancel_booking, pattern=r"^CANCEL$"),
            CommandHandler("cancel", cancel_booking),
            MessageHandler(filters.Regex(r"^(🚀 አዲስ ጅምር|🚀 Open Achawach)$"), open_achawach),
        ],
        allow_reentry=True,
    )
    application.add_handler(guest_booking_conv)

    # 4. Standard Booking Conversation Handler
    booking_conv = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(book_transport, pattern="^(BOOK|BOOK_NIGHT|BOOK_MORNING|BOOK_REGULAR)$")
        ],
        states={
            FULL_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, get_full_name)
            ],
            PHONE_NUMBER: [
                MessageHandler(filters.TEXT | filters.CONTACT, get_phone_number_input),
            ],
            DEPARTMENT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, get_department)
            ],
            DESTINATION: [
                CallbackQueryHandler(select_destination, pattern=r"^DEST_\d+$"),
                CallbackQueryHandler(paginate_destinations, pattern=r"^DESTPAGE_\d+$"),
                CallbackQueryHandler(noop_callback, pattern="^NOOP$"),
            ],
            TRAVEL_DATE: [
                CallbackQueryHandler(select_travel_date, pattern=r"^DATE_\d{4}-\d{2}-\d{2}$"),
            ],
            TRAVEL_TIME: [
                CallbackQueryHandler(select_travel_time, pattern=r"^TIME_\d+$")
            ],
            CONFIRM: [
                CallbackQueryHandler(confirm_booking, pattern="^CONFIRM$"),
                CallbackQueryHandler(cancel_booking, pattern="^CANCEL$"),
            ],
        },
        fallbacks=[
            CallbackQueryHandler(cancel_booking, pattern=r"^CANCEL$"),
            CommandHandler("cancel", cancel_booking),
            MessageHandler(filters.Regex(r"^(🚀 አዲስ ጅምር|🚀 Open Achawach)$"), open_achawach),
        ],
        allow_reentry=True,
    )
    application.add_handler(booking_conv)

    # 5. Callback Queries
    application.add_handler(CallbackQueryHandler(check_membership, pattern="^CHECK_MEMBERSHIP$"))
    application.add_handler(CallbackQueryHandler(cancel_booking, pattern="^CANCEL$"))

    # 6. Commands
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("transport", transport_command))
    application.add_handler(CommandHandler("id", id_command))
    application.add_handler(CommandHandler("test", test_command))
    application.add_handler(CommandHandler("open", post_open_button))
    application.add_handler(CommandHandler("opengroup", open_command))
    application.add_handler(CommandHandler("close", close_command))
    application.add_handler(CommandHandler("sendmenu", send_menu_command))
    application.add_handler(CommandHandler("postopen", post_open_button))
    application.add_handler(CommandHandler("my_bookings", show_my_bookings_message))
    application.add_handler(CommandHandler("my_profile", show_my_profile_message))
    application.add_handler(CommandHandler("help", show_help_message))
    application.add_handler(
        MessageHandler(filters.Regex(r"^(🚀 አዲስ ጅምር|🚀 Open Achawach)$"), open_achawach)
    )

    # 7. Group Member Changes
    application.add_handler(
        ChatMemberHandler(auto_register_group_member, ChatMemberHandler.CHAT_MEMBER)
    )

    # 8. Global Error Handler
    application.add_error_handler(error_handler)

    # 9. Job Queue Schedules
    # Daily Open at 6:00 AM
    application.job_queue.run_daily(
        scheduled_open,
        time=time(6, 0, tzinfo=TIMEZONE),
        name="open_ebc_group",
    )
    # Daily Close at 6:00 PM
    application.job_queue.run_daily(
        scheduled_close,
        time=time(18, 0, tzinfo=TIMEZONE),
        name="close_ebc_group",
    )
    # 🔄 Sends /start menu to the group every 2 minutes (120 seconds)
    application.job_queue.run_repeating(
        auto_send_menu_job,
        interval=120,
        first=10,
        name="auto_menu_2min",
    )

    print("====================================")
    print("🚌 EBC TRANSPORT BOT STARTED")
    print("====================================")

    # NOTE: `drop_pending_updates` must not be passed here. Even with
    # `drop_pending_updates=False` the bootstrap's `deleteWebhook` call uses
    # getUpdates internally and conflicts with our own poller, which makes
    # `run_polling` fail immediately. Omitting the parameter keeps the
    # server from fetching pending updates.
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
