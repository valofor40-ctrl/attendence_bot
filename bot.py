import logging
import json
import os
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
from telegram import Update
from telegram.ext import (
    Application, CommandHandler, ContextTypes
)

# ─────────────────────────────────────────────
#  CONFIG — update BOT_TOKEN before uploading!
# ─────────────────────────────────────────────
BOT_TOKEN      = "8517868986:AAET5SjIqmu5ZlKalB6FCK__-3ce9O8vP3M"
STAFF_GROUP_ID = -5440081061   # 进出报备群组 — staff group
MGMT_GROUP_ID  = -5135223176   # 进出报备群组(report) — management group
NEPAL_TZ       = ZoneInfo("Asia/Kathmandu")
DATA_FILE      = "attendance_data.json"

WORK_START = time(9, 15)   # 9:15 AM
WORK_HOURS = 12            # expected hours per day
# ─────────────────────────────────────────────

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)


# ── JSON save/load ───────────────────────────
def save_data():
    serializable = {}
    for uid, rec in attendance.items():
        r = rec.copy()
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
    if not os.path.exists(DATA_FILE):
        return {}
    with open(DATA_FILE, "r") as f:
        raw = json.load(f)
    result = {}
    for uid, r in raw.items():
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


attendance = load_data()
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
    total_sec  = (now - rec["clock_in"]).total_seconds()
    break_sec  = sum(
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
        break_lines = "  None / 无\n"

    report = (
        f"📋 *Daily Attendance Report / 每日考勤报告*\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"👤 *{name}*\n"
        f"📅 {now.strftime('%A, %d %B %Y')}\n\n"
        f"🟢 Clock In / 上班打卡:  {fmt_time(rec['clock_in'])}\n"
        f"🔴 Clock Out / 下班打卡: {fmt_time(now)}\n\n"
        f"☕ Breaks / 休息:\n{break_lines}\n"
        f"⏸ Total Break Time / 总休息时间:  {duration_str(break_sec)}\n"
        f"💼 Total Working Hours / 总工作时间: *{duration_str(working_sec)}*\n"
        f"━━━━━━━━━━━━━━━━━━"
    )
    return report, working_sec


HELP_TEXT = (
    "👋 *Attendance Bot / 考勤机器人*\n\n"
    "🟢 /startwork — Clock in / 上班打卡\n"
    "🔴 /offwork — Clock out / 下班打卡\n\n"
    "🚽 /toiletshort — Short toilet break 10m / 短暂如厕休息\n"
    "🚽 /toiletlong — Long toilet break 20m / 长时间如厕休息\n"
    "🍽 /food — Food break 30m / 用餐休息\n"
    "🔙 /back — End current break / 结束当前休息\n\n"
    "_Tap any command to use it / 点击命令即可使用_"
)


# ── /start and /help ────────────────────────
async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(HELP_TEXT, parse_mode="Markdown")

async def help_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(HELP_TEXT, parse_mode="Markdown")


# ── CLOCK IN ────────────────────────────────
async def startwork(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user    = update.effective_user
    user_id = user.id
    name    = user.full_name
    now     = datetime.now(NEPAL_TZ)
    rec     = get_record(user_id)
    rec["name"] = name

    if rec["clock_in"]:
        await ctx.bot.send_message(
            user_id,
            "⚠️ You are already clocked in. / 您已经打卡上班了。"
        )
        return

    rec["clock_in"]     = now
    rec["clock_out"]    = None
    rec["breaks"]       = []
    rec["active_break"] = None
    save_data()

    is_late = now.time() > WORK_START

    await ctx.bot.send_message(
        STAFF_GROUP_ID,
        f"✅ *{name}* clocked in / 打卡上班: *{fmt_time(now)}*" +
        (f"\n⚠️ Late / 迟到 — expected / 预计: {WORK_START.strftime('%I:%M %p')}" if is_late else ""),
        parse_mode="Markdown"
    )

    if is_late:
        await ctx.bot.send_message(
            MGMT_GROUP_ID,
            f"⚠️ *Late Clock-In Alert / 迟到提醒*\n"
            f"👤 {name}\n"
            f"🕐 Clocked in / 打卡时间: {fmt_time(now)}\n"
            f"📌 Expected / 应到时间: {WORK_START.strftime('%I:%M %p')}",
            parse_mode="Markdown"
        )


# ── BREAKS ──────────────────────────────────
async def handle_break(update: Update, ctx: ContextTypes.DEFAULT_TYPE, label: str, allowed_min: int):
    user    = update.effective_user
    user_id = user.id
    name    = user.full_name
    now     = datetime.now(NEPAL_TZ)
    rec     = get_record(user_id)
    rec["name"] = name

    if not rec["clock_in"]:
        await ctx.bot.send_message(
            user_id,
            "❌ You haven't clocked in yet. / 您还未打卡上班。\nUse /startwork first. / 请先使用 /startwork 打卡。"
        )
        return

    if rec["active_break"]:
        await ctx.bot.send_message(
            user_id,
            "⚠️ You already have an active break. / 您已有一个进行中的休息。\nUse /back first. / 请先使用 /back 结束休息。"
        )
        return

    rec["active_break"] = {"type": label, "allowed_min": allowed_min, "start": now}
    save_data()

    return_time = now + timedelta(minutes=allowed_min)

    await ctx.bot.send_message(
        STAFF_GROUP_ID,
        f"🔵 *{name}* started / 开始 {label}\n"
        f"🕐 At / 于: *{fmt_time(now)}*\n"
        f"⏱ Estimated time / 预计时间: {allowed_min} minutes / 分钟\n"
        f"🔔 Please return by / 请于 *{fmt_time(return_time)}* 前返回",
        parse_mode="Markdown"
    )


async def toiletshort(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await handle_break(update, ctx, "🚽 Short Toilet Break / 短暂如厕", 10)

async def toiletlong(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await handle_break(update, ctx, "🚽 Long Toilet Break / 长时间如厕", 20)

async def food(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await handle_break(update, ctx, "🍽 Food Break / 用餐休息", 30)


# ── BACK AT DESK ────────────────────────────
async def back(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user    = update.effective_user
    user_id = user.id
    name    = user.full_name
    now     = datetime.now(NEPAL_TZ)
    rec     = get_record(user_id)
    rec["name"] = name

    if not rec["active_break"]:
        await ctx.bot.send_message(
            user_id,
            "ℹ️ You don't have an active break. / 您目前没有进行中的休息。"
        )
        return

    brk          = rec["active_break"]
    duration_sec = (now - brk["start"]).total_seconds()
    duration_m   = duration_sec / 60
    over         = duration_m - brk["allowed_min"]

    brk["end"] = now
    rec["breaks"].append(brk)
    rec["active_break"] = None
    save_data()

    back_msg = (
        f"🔙 *{name}* returned to desk / 已返回座位\n"
        f"📌 After / 休息项目: {brk['type']}\n"
        f"⏱ Duration / 时长: {duration_str(duration_sec)}"
    )

    if over > 2:
        back_msg += (
            f"\n⚠️ *Over limit / 超时 by {int(over)} min / 分钟!*"
            f" (allowed / 允许: {brk['allowed_min']}m)"
        )
        await ctx.bot.send_message(STAFF_GROUP_ID, back_msg, parse_mode="Markdown")
        await ctx.bot.send_message(
            MGMT_GROUP_ID,
            f"⚠️ *Break Overrun / 超时警告*\n"
            f"👤 {name}\n"
            f"📌 {brk['type']}\n"
            f"✅ Allowed / 允许: {brk['allowed_min']}m\n"
            f"❌ Took / 实际: {int(duration_m)}m\n"
            f"📅 {now.strftime('%d %b %Y')}",
            parse_mode="Markdown"
        )
    else:
        await ctx.bot.send_message(STAFF_GROUP_ID, back_msg, parse_mode="Markdown")


# ── CLOCK OUT ───────────────────────────────
async def offwork(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user    = update.effective_user
    user_id = user.id
    name    = user.full_name
    now     = datetime.now(NEPAL_TZ)
    rec     = get_record(user_id)
    rec["name"] = name

    if not rec["clock_in"]:
        await ctx.bot.send_message(
            user_id,
            "❌ You haven't clocked in today. / 您今天还未打卡上班。"
        )
        return

    if rec["active_break"]:
        await ctx.bot.send_message(
            user_id,
            "⚠️ You still have an active break! / 您还有一个进行中的休息！\nUse /back first. / 请先使用 /back 结束休息。"
        )
        return

    rec["clock_out"] = now
    report, working_sec = build_report(name, rec, now)

    daily_summary[user_id] = {
        "name":        name,
        "clock_in":    rec["clock_in"],
        "clock_out":   now,
        "working_sec": working_sec,
        "auto":        False
    }
    save_data()

    await ctx.bot.send_message(STAFF_GROUP_ID, report, parse_mode="Markdown")

    attendance[user_id] = {}
    save_data()


# ── SCHEDULED: 9:45 AM — missing clock-in ───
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
            f"⚠️ *Not Clocked In / 未打卡上班*\n"
            f"📅 {now.strftime('%d %b %Y')} — {fmt_time(now)}\n\n"
            f"{names}",
            parse_mode="Markdown"
        )


# ── SCHEDULED: 9:15 PM — remind clock out ───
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
            f"🔔 *Clock-Out Reminder / 下班提醒*\n"
            f"Not yet clocked out / 尚未下班打卡:\n\n"
            f"{names}\n\n"
            f"_Use /offwork to clock out / 请使用 /offwork 下班打卡_",
            parse_mode="Markdown"
        )


# ── SCHEDULED: 10:00 PM — auto clock-out ────
async def auto_clockout(ctx: ContextTypes.DEFAULT_TYPE):
    now = datetime.now(NEPAL_TZ)

    for user_id, rec in list(attendance.items()):
        if rec.get("clock_in") and not rec.get("clock_out"):
            name = rec.get("name", f"User {user_id}")

            if rec.get("active_break"):
                brk = rec["active_break"]
                brk["end"] = now
                rec["breaks"].append(brk)
                rec["active_break"] = None

            rec["clock_out"] = now
            report, working_sec = build_report(name, rec, now)

            daily_summary[user_id] = {
                "name":        name,
                "clock_in":    rec["clock_in"],
                "clock_out":   now,
                "working_sec": working_sec,
                "auto":        True
            }
            save_data()

            await ctx.bot.send_message(
                STAFF_GROUP_ID,
                f"🤖 *Auto Clock-Out / 自动下班打卡*\n"
                f"_{name} clocked out automatically / 已自动下班打卡 at / 于 {fmt_time(now)}_\n\n"
                + report,
                parse_mode="Markdown"
            )

            attendance[user_id] = {}
            save_data()


# ── SCHEDULED: 10:15 PM — end of day summary ─
async def send_daily_summary(ctx: ContextTypes.DEFAULT_TYPE):
    now = datetime.now(NEPAL_TZ)
    if not daily_summary:
        await ctx.bot.send_message(
            MGMT_GROUP_ID,
            f"📋 *End of Day Summary / 每日总结*\n"
            f"📅 {now.strftime('%A, %d %B %Y')}\n\n"
            f"No staff clocked in today. / 今日无员工打卡。",
            parse_mode="Markdown"
        )
        return

    lines = []
    for rec in daily_summary.values():
        worked   = duration_str(rec["working_sec"])
        short    = ""
        if rec["working_sec"] < WORK_HOURS * 3600:
            short_by = duration_str(WORK_HOURS * 3600 - rec["working_sec"])
            short = f"\n   ⚠️ Short by / 不足: {short_by}"
        auto = " 🤖" if rec["auto"] else ""
        lines.append(
            f"👤 *{rec['name']}*{auto}\n"
            f"   🟢 {fmt_time(rec['clock_in'])}  🔴 {fmt_time(rec['clock_out'])}\n"
            f"   💼 {worked}{short}"
        )

    summary = (
        f"📋 *End of Day Summary / 每日总结*\n"
        f"📅 {now.strftime('%A, %d %B %Y')}\n"
        f"━━━━━━━━━━━━━━━━━━\n\n"
        + "\n\n".join(lines) +
        f"\n\n━━━━━━━━━━━━━━━━━━\n"
        f"Total staff / 总员工: {len(daily_summary)}"
    )
    await ctx.bot.send_message(MGMT_GROUP_ID, summary, parse_mode="Markdown")
    daily_summary.clear()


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
