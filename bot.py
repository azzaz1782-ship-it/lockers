import logging
import json
import os
import asyncio
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes, ConversationHandler
)

# ─── 1. الإعدادات وتحميل المتغيرات ───
load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GROUP_ID = os.getenv("GROUP_ID")

# استخراج معرفات المديرين كقائمة من الأرقام
admin_ids_str = os.getenv("ADMIN_IDS", "")
ADMIN_IDS = [int(id_str.strip()) for id_str in admin_ids_str.split(",") if id_str.strip().isdigit()]

logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

DATA_FILE = "lockers_data.json"

# قفل التزامن لمنع تلف ملف JSON عند الحجز المتزامن
DATA_LOCK = asyncio.Lock()

# ─── 2. دوال التعامل مع البيانات (مع حماية التزامن) ───
async def load_data():
    async with DATA_LOCK:
        if os.path.exists(DATA_FILE):
            try:
                with open(DATA_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.error(f"Error loading data: {e}")
        return {"grade4": {}, "grade5": {}}

async def save_data(data):
    async with DATA_LOCK:
        try:
            with open(DATA_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"Error saving data: {e}")

# التحقق من الحجز المسبق للمستخدم
async def has_user_booked(user_id, data):
    for grade in ["grade4", "grade5"]:
        for info in data[grade].values():
            if info.get("user_id") == user_id:
                return True
    return False

# ─── تعريف الحالات (تم تقليصها لزيادة الكفاءة) ───
(CHOOSE_GRADE, GRADE5_LOCKER, GRADE5_PARTNERS, GRADE4_STUDENTS, CONFIRM) = range(5)

# ─── 3. دوال التسجيل والمحادثة ───
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    keyboard = [["🚀 بدء عملية التسجيل"]]
    reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True, one_time_keyboard=True)
    
    await update.message.reply_text(
        "👋 أهلاً بك في نظام التسجيل الإلكتروني للخزائن.\n\nاضغط على الزر بالأسفل للبدء:",
        reply_markup=reply_markup
    )
    return ConversationHandler.END

async def trigger_registration(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    data = await load_data()
    
    # 🛡️ منع الحجز المزدوج
    if await has_user_booked(user_id, data):
        await update.message.reply_text(
            "⚠️ عذراً، لقد قمت بحجز/طلب خزنة مسبقاً. لا يمكنك الحجز أكثر من مرة.",
            reply_markup=ReplyKeyboardRemove()
        )
        return ConversationHandler.END

    keyboard = [
        [InlineKeyboardButton("📚 السنة الرابعة", callback_data="grade4")],
        [InlineKeyboardButton("📚 السنة الخامسة", callback_data="grade5")]
    ]
    
    await update.message.reply_text(
        "🎓 جاري بدء التسجيل... يرجى اختيار السنة الدراسية:",
        reply_markup=ReplyKeyboardRemove() 
    )
    await update.message.reply_text(
        "اختر من هنا 👇:",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )
    return CHOOSE_GRADE

async def choose_grade(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    grade = query.data
    context.user_data["grade"] = grade
    
    if grade == "grade5":
        await query.edit_message_text("🔢 *السنة الخامسة*\n\nيرجى إدخال رقم الخزنة المطلوبة (1-62):", parse_mode="Markdown")
        return GRADE5_LOCKER
    else:
        # 🌟 تحسين تجربة المستخدم: طلب الأسماء دفعة واحدة
        await query.edit_message_text(
            "👤 *السنة الرابعة*\n\nيرجى إدخال أسماء الطلاب الثلاثة (الاسم الثلاثي).\n"
            "اكتب كل اسم في **سطر منفصل** كالتالي:\n\n"
            "أحمد محمد علي\nخالد عمر حسن\nيوسف محمود سعيد", 
            parse_mode="Markdown"
        )
        return GRADE4_STUDENTS

# ─── السنة الخامسة ───
async def grade5_locker(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    if not text.isdigit() or not (1 <= int(text) <= 62):
        await update.message.reply_text("⚠️ يرجى إدخال رقم صحيح من 1 إلى 62.")
        return GRADE5_LOCKER
    
    data = await load_data()
    if text in data["grade5"]:
        await update.message.reply_text(f"⚠️ الخزنة رقم {text} محجوزة مسبقاً، اختر رقماً آخر.")
        return GRADE5_LOCKER
        
    context.user_data["locker"] = text
    await update.message.reply_text(f"✅ الخزنة {text} متاحة.\nأدخل أسماء الشركاء (كل اسم في سطر منفصل):")
    return GRADE5_PARTNERS

async def grade5_partners(update: Update, context: ContextTypes.DEFAULT_TYPE):
    partners = [p.strip() for p in update.message.text.split("\n") if p.strip()]
    if not partners:
        await update.message.reply_text("⚠️ يرجى إدخال الأسماء بشكل صحيح.")
        return GRADE5_PARTNERS
        
    context.user_data["partners"] = partners
    keyboard = [[InlineKeyboardButton("✅ تأكيد الحجز", callback_data="confirm"), InlineKeyboardButton("❌ إلغاء", callback_data="cancel")]]
    await update.message.reply_text(
        f"📋 *مراجعة بيانات الخامسة*\nرقم الخزنة: {context.user_data['locker']}\nالأسماء:\n- " + "\n- ".join(partners), 
        reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown"
    )
    return CONFIRM

# ─── السنة الرابعة ───
async def grade4_students(update: Update, context: ContextTypes.DEFAULT_TYPE):
    students = [s.strip() for s in update.message.text.split("\n") if s.strip()]
    
    if len(students) < 2:
        await update.message.reply_text("⚠️ يرجى إدخال أسماء الطلاب في أسطر منفصلة (على الأقل طالبين أو ثلاثة).")
        return GRADE4_STUDENTS
        
    context.user_data["students"] = students
    
    # تعيين ID عشوائي غير مستخدم
    data = await load_data()
    used = set(int(k) for k in data["grade4"].keys() if k.isdigit())
    next_id = next(str(i) for i in range(1, 1000) if i not in used)
    context.user_data["locker"] = next_id 
    
    keyboard = [[InlineKeyboardButton("✅ إرسال الطلب", callback_data="confirm"), InlineKeyboardButton("❌ إلغاء", callback_data="cancel")]]
    msg = "📋 *مراجعة بيانات الطلب - السنة الرابعة*\n\nالطلاب:\n- " + "\n- ".join(students)
    await update.message.reply_text(msg, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
    return CONFIRM

# ─── التأكيد النهائي ───
async def confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    if query.data == "cancel":
        await query.edit_message_text("❌ تم إلغاء العملية.")
        return ConversationHandler.END

    data = await load_data()
    user_id = update.effective_user.id
    
    # فحص أخير لتجنب الحجز المزدوج في اللحظات الأخيرة
    if await has_user_booked(user_id, data):
        await query.edit_message_text("⚠️ عذراً، يبدو أنه تم تسجيل طلب لك مسبقاً.")
        return ConversationHandler.END

    grade = context.user_data["grade"]
    locker_id = context.user_data["locker"]
    
    if grade == "grade5":
        partners = context.user_data["partners"]
        data["grade5"][locker_id] = {"locker": locker_id, "partners": partners, "user_id": user_id}
        p_text = "، ".join(partners)
        user_reply = f"✅ *تم تسجيل الخزنة بنجاح!*\n\nالسنة: الخامسة\nرقم الخزنة: {locker_id}\nالأسماء: {p_text}"
        group_reply = f"🆕 *حجز جديد (خامسة)*\n🔢 خزنة رقم: {locker_id}\n👥 الطلاب: {p_text}\n🆔 بواسطة: `{user_id}`"
    else:
        students = context.user_data["students"]
        data["grade4"][locker_id] = {"locker": locker_id, "students": students, "user_id": user_id}
        s_text = "، ".join(students)
        user_reply = f"✅ *تم استلام طلبكم بنجاح!*\n\nرقم الطلب الخاص بكم: `{locker_id}`\nيرجى الاحتفاظ برقم الطلب للمراجعة لاحقاً."
        group_reply = f"🆕 *طلب جديد (رابعة)*\n🔢 رقم الطلب (مؤقت): {locker_id}\n👥 الطلاب: {s_text}\n🆔 بواسطة: `{user_id}`"

    await save_data(data)
    await query.edit_message_text(user_reply, parse_mode="Markdown")

    if GROUP_ID:
        try:
            await context.bot.send_message(chat_id=GROUP_ID, text=group_reply, parse_mode="Markdown")
        except Exception as e:
            logger.error(f"Error sending to group: {e}")

    return ConversationHandler.END

# معالجة الخطأ إذا أرسل المستخدم نصاً بدلاً من الضغط على زر التأكيد
async def invalid_confirm_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("⚠️ يرجى الضغط على الزر (✅ تأكيد) أو (❌ إلغاء) الموجود في الرسالة السابقة.")
    return CONFIRM

# ─── 4. الأوامر الإدارية (محمية) ───
def is_admin(user_id):
    return user_id in ADMIN_IDS

async def list_all(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ عذراً، لا تملك صلاحية لاستخدام هذا الأمر.")
        return

    data = await load_data()
    msg = "📋 *السجلات الحالية:*\n\n"
    for g in ["grade5", "grade4"]:
        label = "السنة الخامسة" if g=="grade5" else "السنة الرابعة (الطلبات)"
        if data[g]:
            msg += f"🔸 *{label}:*\n"
            for k in sorted(data[g].keys(), key=lambda x: int(x) if x.isdigit() else x):
                names = "، ".join(data[g][k].get("partners", data[g][k].get("students", [])))
                msg += f" - خزنة/رقم {k}: {names}\n"
            msg += "\n"
            
    await update.message.reply_text(msg if "خزنة/رقم" in msg else "📭 لا توجد بيانات مسجلة.")

async def search_student(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ عذراً، لا تملك صلاحية لاستخدام هذا الأمر.")
        return

    if not context.args:
        await update.message.reply_text("🔍 يرجى كتابة الاسم للبحث.\nمثال: `/search أحمد`", parse_mode="Markdown")
        return
        
    name = " ".join(context.args).lower()
    data = await load_data()
    found = []
    
    for g in ["grade5", "grade4"]:
        for k, v in data[g].items():
            names = v.get("partners", v.get("students", []))
            if any(name in n.lower() for n in names):
                tag = "خامسة" if g=="grade5" else "رابعة"
                found.append(f"📍 {tag} | رقم {k} | الطلاب: {', '.join(names)}")
                
    await update.message.reply_text("\n".join(found) if found else "❌ لم يتم العثور على نتائج.")

async def delete_locker(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ عذراً، لا تملك صلاحية لاستخدام هذا الأمر.")
        return

    if len(context.args) < 2:
        await update.message.reply_text("🗑️ الاستخدام الصحيح: `/delete 4 15` أو `/delete 5 20`", parse_mode="Markdown")
        return
        
    grade = f"grade{context.args[0]}"
    lock = str(context.args[1])
    data = await load_data()
    
    if grade in data and lock in data[grade]:
        del data[grade][lock]
        await save_data(data)
        await update.message.reply_text(f"✅ تم حذف الخزنة/الطلب رقم {lock} من {grade} بنجاح.")
    else:
        await update.message.reply_text("❌ الرقم غير موجود في قاعدة البيانات.")

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("❌ تم إلغاء العملية. اضغط /start للبدء من جديد.", reply_markup=ReplyKeyboardRemove())
    return ConversationHandler.END

# ─── 5. إعداد التطبيق ───
def main():
    app = Application.builder().token(TOKEN).build()
    
    conv = ConversationHandler(
        entry_points=[
            CommandHandler("start", start),
            MessageHandler(filters.Regex("^🚀 بدء عملية التسجيل$"), trigger_registration)
        ],
        states={
            CHOOSE_GRADE: [CallbackQueryHandler(choose_grade)],
            GRADE5_LOCKER: [MessageHandler(filters.TEXT & ~filters.COMMAND, grade5_locker)],
            GRADE5_PARTNERS: [MessageHandler(filters.TEXT & ~filters.COMMAND, grade5_partners)],
            GRADE4_STUDENTS: [MessageHandler(filters.TEXT & ~filters.COMMAND, grade4_students)], # دمجنا إدخال الأسماء هنا
            CONFIRM: [
                CallbackQueryHandler(confirm),
                MessageHandler(filters.TEXT & ~filters.COMMAND, invalid_confirm_input) # معالجة إدخال نصي خاطئ بدل الزر
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )
    
    app.add_handler(conv)
    app.add_handler(CommandHandler("list", list_all))
    app.add_handler(CommandHandler("search", search_student))
    app.add_handler(CommandHandler("delete", delete_locker))
    
    print("🚀 البوت يعمل الآن بشكل آمن ومحسن...")
    app.run_polling()

if __name__ == "__main__":
    main()