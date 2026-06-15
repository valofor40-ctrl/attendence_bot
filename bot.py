import logging
import json
import os
from datetime import datetime, time
from zoneinfo import ZoneInfo
from telegram import Update
from telegram.ext import (
    Application, CommandHandler, ContextTypes
)

# ─────────────────────────────────────────────
#  CONFIG
# ─────────────────────────────────────────────
BOT_TOKEN      = "8517868986:AAET5SjIqmu5ZlKalB6FCK__-3ce9O8vP3M"
STAFF_GROUP_ID = -5135223176
MGMT_GROUP_ID  = -5440081061
NEPAL_TZ       = ZoneInfo("Asia/Kathmandu")
DATA_FILE      = "attendance_data.json"

# Work schedule
WORK_START    = time(9, 15)   # 9:15 AM
WORK_HOURS    = 12            # expected hours per day
# ─────────────────────────────────────────────

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)


# ── JSON save/load ───────────────────────────
def save_data():
    """Save attendance dict to JSON file."""
    serializable = {}
    for uid, rec in attendance.items():
        r = rec.copy()
        # Convert datetime objects to ISO strings
        if r.get("clock_in"):
            r["clock_in"] = r["clock_in"].isoformat()
        if r.get("clock_out"):
            r["clock_out"] = r["clock_out"].isoformat()
        breaks = []
        for b in r.get("breaks", []):
            bc = b.copy()
            if bc.get("start"):
                bc["start"] = bc["start"].isoformat()
            if bc.get("end"):
                bc["end"] = bc["end"].isoformat()
            breaks.append(bc)
        r["breaks"] = breaks
        if r.get("active_break"):
            ab = r["active_break"].copy()
            if ab.get("start"):
                ab["start"] = ab["start"].isoformat()
            r["active_break"] = ab
        serializable[str(uid)] = r
    with open(DATA_FILE, "w") as f:
        json.dump(serializable, f, indent=2)


def load_data():
    """Load attendance dict from JSON file."""
    if not os.path.exists(DATA_FILE):
        return {}
    with open(DATA_FILE, "r") as f:
        raw = json.load(f)
    result = {}
    for uid, r in raw.items():
        # Convert ISO strings back to datetime objects
        if r.get("clock_in"):
            r["clock_in"] = datetime.fromisoformat(r["clock_in"])
        if r.get("clock_out"):
            r["clock_out"] = datetime.fromisoformat(r["clock_out"])
        breaks = []
        for b in r.get("breaks", []):
            if b.get("start"):
                b["start"] = datetime.fromisoformat(b["start"])
            if b.get("end"):
                b["end"] = datetime.fromisoformat(b["end"])
            breaks.append(b)
        r["breaks"] = breaks
        if r.get("active_break"):
            ab = r["active_break"]
            if ab.get("start"):
                ab["start"] = datetime.fromisoformat(ab["start"])
            r["active_break"] = ab
        result[int(uid)] = r
    return result


# Load existing data on startup
attendance = load_data()

# Collects each worker's day as they clock out — sent as one summary at 10 PM
daily_summary = {}
print(f"✅ Loaded {len(attendance)} attendance record(s) from file.")


def get_record(user_id):
    if user_id not in attendance:
        attendance[user_id] = {
            "name": "",
            "clock_in": None,
            "clock_out": None,
            "breaks": [],
            "active_break": None,
        }
    return attendance[user_id]


def fmt_time(dt):
    if not dt:
        return "—"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=NEPAL_TZ)
    return dt.strftime("%I:%M %p")


def duration_str(seconds):
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    if h:
        return f"{h}h {m}m"
    return f"{m}m"


def build_report(name, rec, now):
    total_sec   = (now - rec["clock_in"]).total_seconds()
    break_sec   = sum(
        (b["end"] - b["start"]).total_seconds()
        for b in rec["breaks"] if "end" in b
    )
    working_sec = total_sec - break_sec

    break_lines = ""
    for b in rec["breaks"]:
        if "end" in b:
            d = (b["end"] - b["start"]).total_seconds()
            break_lines += f"  • {b['type']}: {duration_str(d)}\n"
    if not break_lines:
        break_lines = "  None\n"

    report = (
        f"📋 *Daily Attendance Report*\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"👤 *{name}*\n"
        f"📅 {now.strftime('%A, %d %B %Y')}\n\n"
        f"🟢 Clock In:  {fmt_time(rec['clock_in'])}\n"
        f"🔴 Clock Out: {fmt_time(now)}\n\n"
        f"☕ Breaks:\n{break_lines}\n"
        f"⏸ Total Break Time:  {duration_str(break_sec)}\n"
        f"💼 Total Working Hours: *{duration_str(working_sec)}*\n"
        f"━━━━━━━━━━━━━━━━━━"
    )
    return report, working_sec


HELP_TEXT = (
    "👋 *Attendance Bot Commands*\n\n"
    "🟢 /startwork — Clock in\n"
    "🔴 /offwork — Clock out\n\n"
    "🚽 /toiletshort — Short toilet break (10m)\n"
    "🚽 /toiletlong — Long toilet break (20m)\n"
    "🍽 /food — Food break (30m)\n"
    "🔙 /back — End current break\n\n"
    "_Tap any command above to use it instantly!_"
)


# ── Private chat guard ──────────────────────
async def is_private(update: Update) -> bool:
    """Returns True only if message is from a private chat (DM to bot)."""
    return update.effective_chat.type == "private"


# ── /start and /help ────────────────────────
async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await is_private(update):
        return
    await update.message.reply_text(HELP_TEXT, parse_mode="Markdown")

async def help_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await is_private(update):
        return
    await update.message.reply_text(HELP_TEXT, parse_mode="Markdown")


# ── CLOCK IN ────────────────────────────────
async def startwork(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await is_private(update):
        return
    user = update.effective_user
    user_id = user.id
    name = user.full_name
    now = datetime.now(NEPAL_TZ)
    rec = get_record(user_id)
    rec["name"] = name

    if rec["clock_in"]:
        await update.message.reply_text("⚠️ You are already clocked in.")
        return

    rec["clock_in"] = now
    rec["clock_out"] = None
    rec["breaks"] = []
    rec["active_break"] = None
    save_data()

    is_late = now.time() > WORK_START

    await ctx.bot.send_message(
        STAFF_GROUP_ID,
        f"✅ *{name}* clocked in at *{fmt_time(now)}*" +
        (f"\n⚠️ Late — expected by {WORK_START.strftime('%I:%M %p')}" if is_late else ""),
        parse_mode="Markdown"
    )

    if is_late:
        await ctx.bot.send_message(
            MGMT_GROUP_ID,
            f"⚠️ *Late Clock-In Alert*\n"
            f"👤 {name}\n"
            f"🕐 Clocked in at {fmt_time(now)}\n"
            f"📌 Expected by {WORK_START.strftime('%I:%M %p')}",
            parse_mode="Markdown"
        )
        await update.message.reply_text(
            f"✅ Clocked in at *{fmt_time(now)}*\n⚠️ You are late!",
            parse_mode="Markdown"
        )
    else:
        await update.message.reply_text(
            f"✅ Clocked in at *{fmt_time(now)}*. Have a great shift!",
            parse_mode="Markdown"
        )


# ── BREAKS ──────────────────────────────────
async def handle_break(update: Update, ctx: ContextTypes.DEFAULT_TYPE, label: str, allowed_min: int):
    if not await is_private(update):
        return
    user = update.effective_user
    user_id = user.id
    name = user.full_name
    now = datetime.now(NEPAL_TZ)
    rec = get_record(user_id)
    rec["name"] = name

    if not rec["clock_in"]:
        await update.message.reply_text("❌ You haven't clocked in yet. Use /startwork first.")
        return

    if rec["active_break"]:
        await update.message.reply_text("⚠️ You already have an active break. Use /back first.")
        return

    rec["active_break"] = {"type": label, "allowed_min": allowed_min, "start": now}
    save_data()

    await ctx.bot.send_message(
        STAFF_GROUP_ID,
        f"🔵 *{name}* started {label} at *{fmt_time(now)}*",
        parse_mode="Markdown"
    )
    await update.message.reply_text(
        f"{label} started at *{fmt_time(now)}*\n"
        f"⏱ Please return within *{allowed_min} minutes*.\n"
        f"Use /back when you return.",
        parse_mode="Markdown"
    )


async def toiletshort(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await handle_break(update, ctx, "🚽 Short Toilet Break", 10)

async def toiletlong(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await handle_break(update, ctx, "🚽 Long Toilet Break", 20)

async def food(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await handle_break(update, ctx, "🍽 Food Break", 30)


# ── BACK AT DESK ────────────────────────────
async def back(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await is_private(update):
        return
    user = update.effective_user
    user_id = user.id
    name = user.full_name
    now = datetime.now(NEPAL_TZ)
    rec = get_record(user_id)
    rec["name"] = name

    if not rec["active_break"]:
        await update.message.reply_text("ℹ️ You don't have an active break.")
        return

    brk = rec["active_break"]
    duration_sec = (now - brk["start"]).total_seconds()
    duration_m   = duration_sec / 60
    over         = duration_m - brk["allowed_min"]

    brk["end"] = now
    rec["breaks"].append(brk)
    rec["active_break"] = None
    save_data()

    back_msg = (
        f"🔙 *{name}* returned to desk after {brk['type']}\n"
        f"⏱ Duration: {duration_str(duration_sec)}"
    )

    if over > 2:
        back_msg += f"\n⚠️ *Over limit by {int(over)} minutes!* (allowed: {brk['allowed_min']}m)"
        await ctx.bot.send_message(STAFF_GROUP_ID, back_msg, parse_mode="Markdown")
        await ctx.bot.send_message(
            MGMT_GROUP_ID,
            f"⚠️ *Break Overrun Alert*\n"
            f"👤 {name}\n"
            f"📌 {brk['type']} — allowed {brk['allowed_min']}m, took {int(duration_m)}m\n"
            f"📅 {now.strftime('%d %b %Y')}",
            parse_mode="Markdown"
        )
    else:
        await ctx.bot.send_message(STAFF_GROUP_ID, back_msg, parse_mode="Markdown")

    await update.message.reply_text(back_msg, parse_mode="Markdown")


# ── CLOCK OUT ───────────────────────────────
async def offwork(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await is_private(update):
        return
    user = update.effective_user
    user_id = user.id
    name = user.full_name
    now = datetime.now(NEPAL_TZ)
    rec = get_record(user_id)
    rec["name"] = name

    if not rec["clock_in"]:
        await update.message.reply_text("❌ You haven't clocked in today.")
        return

    if rec["active_break"]:
        await update.message.reply_text("⚠️ You still have an active break! Use /back first.")
        return

    rec["clock_out"] = now
    report, working_sec = build_report(name, rec, now)

    # Save to daily summary before clearing record
    daily_summary[user_id] = {
        "name": name,
        "clock_in": rec["clock_in"],
        "clock_out": now,
        "working_sec": working_sec,
        "auto": False
    }
    save_data()

    # Staff group — full report
    await ctx.bot.send_message(STAFF_GROUP_ID, report, parse_mode="Markdown")
    await update.message.reply_text(report + "\n\n✅ Good night! See you tomorrow.", parse_mode="Markdown")

    attendance[user_id] = {}
    save_data()


# ── SCHEDULED: 10:15 PM — end of day summary to management ──
async def send_daily_summary(ctx: ContextTypes.DEFAULT_TYPE):
    now = datetime.now(NEPAL_TZ)
    if not daily_summary:
        await ctx.bot.send_message(
            MGMT_GROUP_ID,
            f"📋 *End of Day Summary*\n"
            f"📅 {now.strftime('%A, %d %B %Y')}\n\n"
            f"No staff clocked in today.",
            parse_mode="Markdown"
        )
        return

    lines = []
    for rec in daily_summary.values():
        worked = duration_str(rec["working_sec"])
        short = ""
        if rec["working_sec"] < WORK_HOURS * 3600:
            short_by = duration_str(WORK_HOURS * 3600 - rec["working_sec"])
            short = f" ⚠️ short by {short_by}"
        auto = " 🤖 auto" if rec["auto"] else ""
        lines.append(
            f"👤 *{rec['name']}*\n"
            f"   🟢 {fmt_time(rec['clock_in'])}  🔴 {fmt_time(rec['clock_out'])}{auto}\n"
            f"   💼 {worked}{short}"
        )

    summary = (
        f"📋 *End of Day Summary*\n"
        f"📅 {now.strftime('%A, %d %B %Y')}\n"
        f"━━━━━━━━━━━━━━━━━━\n\n"
        + "\n\n".join(lines) +
        f"\n\n━━━━━━━━━━━━━━━━━━\n"
        f"Total staff: {len(daily_summary)}"
    )
    await ctx.bot.send_message(MGMT_GROUP_ID, summary, parse_mode="Markdown")
    daily_summary.clear()


# ── SCHEDULED: 9:45 AM — missing clock-in check ──
async def check_missing_clockin(ctx: ContextTypes.DEFAULT_TYPE):
    now = datetime.now(NEPAL_TZ)
    missing = [
        rec["name"]
        for rec in attendance.values()
        if rec.get("name") and not rec.get("clock_in")
    ]
    if missing:
        names = "\n".join(f"  • {n}" for n in missing)
        await ctx.bot.send_message(
            MGMT_GROUP_ID,
            f"⚠️ *Members Who Have Not Clocked In*\n"
            f"📅 {now.strftime('%d %b %Y')} — {fmt_time(now)}\n\n"
            f"{names}",
            parse_mode="Markdown"
        )


# ── SCHEDULED: 9:15 PM — remind to clock out ──
async def remind_clockout(ctx: ContextTypes.DEFAULT_TYPE):
    still_in = [
        rec["name"]
        for rec in attendance.values()
        if rec.get("name") and rec.get("clock_in") and not rec.get("clock_out")
    ]
    if still_in:
        names = "\n".join(f"  • {n}" for n in still_in)
        await ctx.bot.send_message(
            STAFF_GROUP_ID,
            f"🔔 *Clock-Out Reminder*\n"
            f"The following members have not clocked out yet:\n\n"
            f"{names}\n\n"
            f"_Please use /offwork to clock out._",
            parse_mode="Markdown"
        )


# ── SCHEDULED: 10:00 PM — auto clock-out ────
async def auto_clockout(ctx: ContextTypes.DEFAULT_TYPE):
    now = datetime.now(NEPAL_TZ)

    for user_id, rec in list(attendance.items()):
        if rec.get("clock_in") and not rec.get("clock_out"):
            name = rec.get("name", f"User {user_id}")

            # Close any open break first
            if rec.get("active_break"):
                brk = rec["active_break"]
                brk["end"] = now
                rec["breaks"].append(brk)
                rec["active_break"] = None

            rec["clock_out"] = now
            report, working_sec = build_report(name, rec, now)

            # Save to daily summary
            daily_summary[user_id] = {
                "name": name,
                "clock_in": rec["clock_in"],
                "clock_out": now,
                "working_sec": working_sec,
                "auto": True
            }
            save_data()

            # Staff group — auto clock-out notice
            await ctx.bot.send_message(
                STAFF_GROUP_ID,
                f"🤖 *Auto Clock-Out*\n"
                f"_{name} was automatically clocked out at {fmt_time(now)}_\n\n"
                + report,
                parse_mode="Markdown"
            )

            attendance[user_id] = {}
            save_data()


# ── Main ────────────────────────────────────
def main():
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start",       start))
    app.add_handler(CommandHandler("help",        help_cmd))
    app.add_handler(CommandHandler("startwork",   startwork))
    app.add_handler(CommandHandler("offwork",     offwork))
    app.add_handler(CommandHandler("toiletshort", toiletshort))
    app.add_handler(CommandHandler("toiletlong",  toiletlong))
    app.add_handler(CommandHandler("food",        food))
    app.add_handler(CommandHandler("back",        back))

    jq = app.job_queue
    jq.run_daily(check_missing_clockin, time=time(9,  45, tzinfo=NEPAL_TZ), name="missing_clockin")
    jq.run_daily(remind_clockout,       time=time(21, 15, tzinfo=NEPAL_TZ), name="remind_clockout")
    jq.run_daily(auto_clockout,         time=time(22,  0, tzinfo=NEPAL_TZ), name="auto_clockout")
    jq.run_daily(send_daily_summary,    time=time(22, 15, tzinfo=NEPAL_TZ), name="daily_summary")

    print("✅ Attendance Bot is running... Press Ctrl+C to stop.")
    app.run_polling()


if __name__ == "__main__":
    main()
