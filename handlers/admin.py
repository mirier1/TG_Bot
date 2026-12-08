from aiogram import Router, F, Bot
from aiogram.types import Message, CallbackQuery, BufferedInputFile, InlineKeyboardButton
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import AsyncSessionLocal
from models import Question, User, GameResult, QuizResult, Feedback, AmbassadorApplication, UserActivity, BotSettings, VideoContest
from config import ADMIN_IDS, ADMIN_CHAT_ID
from sqlalchemy import select, func
from datetime import datetime, timedelta
from keyboards.admin_kb import get_admin_help_kb

import csv, io, zipfile, html, asyncio

router = Router()


class ReplyQuestionState(StatesGroup):
    waiting_answer = State()


class BroadcastState(StatesGroup):
    waiting_for_message = State()


def is_admin(message: Message) -> bool:
    return message.from_user.id in ADMIN_IDS


def is_admin_cb(callback: CallbackQuery) -> bool:
    return callback.from_user.id in ADMIN_IDS


def get_back_to_admin_kb():
    return InlineKeyboardBuilder().row(
        InlineKeyboardButton(text="◀️ Назад в админ-меню", callback_data="admin_back_to_help")
    ).as_markup()


async def _send_answer_to_user(bot: Bot, question_id: int, answer_text: str) -> tuple[bool, str]:
    async with AsyncSessionLocal() as session:
        stmt = select(Question).where(Question.id == question_id)
        question = (await session.execute(stmt)).scalar_one_or_none()

        if not question:
            return False, f"❌ Вопрос <code>#{question_id}</code> не найден."

        is_additional = question.status == "answered"
        header = (
            "📩 <b>Дополнение к ответу эксперта:</b>"
            if is_additional
            else "📩 <b>На ваш вопрос эксперт ответил:</b>"
        )

        safe_question = html.escape(question.text)
        safe_answer = html.escape(answer_text)

        user_msg_text = (
            f"{header}\n\n"
            f"<blockquote>❓ <i>{safe_question}</i></blockquote>\n\n"
            f"{safe_answer}"
        )

        reply_kb = InlineKeyboardBuilder().row(
            InlineKeyboardButton(text="❓ Задать ещё вопрос", callback_data="menu_question")
        ).as_markup()

        try:
            await bot.send_message(
                question.user_id,
                user_msg_text,
                reply_markup=reply_kb,
                parse_mode="HTML"
            )
            if is_additional and question.answer:
                question.answer = f"{question.answer}\n\n---\n{answer_text}"
            else:
                question.status = "answered"
                question.answer = answer_text
            question.answered_at = datetime.utcnow()
            await session.commit()

            status_note = "Дополнительный ответ" if is_additional else "Ответ"
            return True, f"✅ {status_note} отправлен пользователю {html.escape(str(question.user_name))} (вопрос <code>#{question.id}</code>)."
        except Exception as e:
            return False, f"❌ Ошибка отправки: {html.escape(str(e))}"


# ---------- ОТВЕТ НА ВОПРОС ЧЕРЕЗ КНОПКУ ----------
@router.callback_query(F.data.startswith("reply_q_"), F.func(is_admin_cb))
async def start_reply_button(callback: CallbackQuery, state: FSMContext):
    if callback.message.chat.id != ADMIN_CHAT_ID:
        await callback.answer("❌ Отвечать на вопросы можно только в админ-чате.", show_alert=True)
        return

    try:
        question_id = int(callback.data.split("_")[2])
    except (ValueError, IndexError):
        await callback.answer("❌ Некорректный ID вопроса", show_alert=True)
        return

    async with AsyncSessionLocal() as session:
        question = await session.scalar(select(Question).where(Question.id == question_id))
        if not question:
            await callback.answer("❌ Вопрос не найден", show_alert=True)
            return
        q_preview = html.escape(question.text[:250])

    await state.update_data(reply_question_id=question_id)
    await state.set_state(ReplyQuestionState.waiting_answer)

    cancel_kb = InlineKeyboardBuilder().row(
        InlineKeyboardButton(text="❌ Отмена", callback_data="reply_q_cancel")
    ).as_markup()

    await callback.message.answer(
        f"✍️ <b>Введите ответ на вопрос</b> <code>#{question_id}</code>:\n\n"
        f"<blockquote><i>{q_preview}</i></blockquote>\n\n"
        f"Отправьте текст ответа следующим сообщением.",
        reply_markup=cancel_kb,
        parse_mode="HTML"
    )
    await callback.answer()


@router.callback_query(F.data == "reply_q_cancel", F.func(is_admin_cb))
async def cancel_reply_button(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("❌ Ввод ответа отменён.")
    await callback.answer()


@router.message(ReplyQuestionState.waiting_answer, ~(F.text & F.text.startswith("/")), F.func(is_admin))
async def process_reply_button_text(message: Message, state: FSMContext, bot: Bot):
    if message.chat.id != ADMIN_CHAT_ID:
        return

    if not message.text or not message.text.strip():
        await message.reply("❌ Пожалуйста, отправьте ответ текстовым сообщением.")
        return

    data = await state.get_data()
    question_id = data.get("reply_question_id")
    await state.clear()

    if not question_id:
        await message.reply("⚠️ Сессия ответа устарела. Нажмите кнопку «Ответить» ещё раз.")
        return

    ok, res_text = await _send_answer_to_user(bot, question_id, message.text.strip())

    more_kb = InlineKeyboardBuilder().row(
        InlineKeyboardButton(text=f"➕ Дополнить ответ #{question_id}", callback_data=f"reply_q_{question_id}")
    ).as_markup()

    await message.reply(res_text, reply_markup=more_kb if ok else None, parse_mode="HTML")
# ---------- ЗАПАСНОЙ ОТВЕТ ЧЕРЕЗ КОМАНДУ /reply ----------
@router.message(Command("reply"), F.func(is_admin))
async def reply_to_question(message: Message, command: CommandObject, bot: Bot):
    if message.chat.id != ADMIN_CHAT_ID:
        await message.reply("❌ Отвечать на вопросы через <code>/reply</code> можно только в официальном чате администраторов.", parse_mode="HTML")
        return

    if not command.args:
        await message.reply("❌ Формат: <code>/reply &lt;ID_вопроса&gt; &lt;текст ответа&gt;</code>", parse_mode="HTML")
        return

    try:
        parts = command.args.split(" ", 1)
        question_id = int(parts[0])
        answer_text = parts[1].strip() if len(parts) > 1 else ""
        if not answer_text:
            await message.reply("❌ Текст ответа не может быть пустым")
            return
    except ValueError:
        await message.reply("❌ Неверный формат ID вопроса")
        return

    _, res_text = await _send_answer_to_user(bot, question_id, answer_text)
    await message.reply(res_text, parse_mode="HTML")


# ---------- ВЫГРУЗКА FEEDBACK ----------
@router.message(Command("export_feedback"), F.func(is_admin))
async def export_feedback(message: Message):
    async with AsyncSessionLocal() as session:
        stmt = select(Feedback).order_by(Feedback.created_at.desc())
        feedbacks = (await session.execute(stmt)).scalars().all()

    if not feedbacks:
        await message.answer("📭 Нет данных для выгрузки")
        return

    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")
    writer.writerow(["id", "user_id", "sdg_id", "usefulness", "interest", "clarity", "created_at"])
    for f in feedbacks:
        writer.writerow([f.id, f.user_id, f.sdg_id, f.usefulness, f.interest, f.clarity, f.created_at])

    file = BufferedInputFile(output.getvalue().encode("utf-8-sig"), filename="feedback.csv")
    await message.answer_document(file, caption="📊 Выгрузка обратной связи")


# ---------- ЗАЯВКИ ПОСЛАННИКОВ (ВКЛЮЧАЯ ЗАПРОС НА ИЗМЕНЕНИЕ СТАТУСА/ДАННЫХ) ----------
@router.message(Command("approve"), F.func(is_admin))
async def approve_ambassador(message: Message, command: CommandObject, bot: Bot):
    if not command.args:
        await message.reply("❌ Формат: <code>/approve &lt;ID_заявки&gt;</code>", parse_mode="HTML")
        return
    try:
        application_id = int(command.args.strip())
    except ValueError:
        await message.reply("❌ Неверный формат ID заявки")
        return

    async with AsyncSessionLocal() as session:
        application = await session.scalar(
            select(AmbassadorApplication).where(AmbassadorApplication.id == application_id)
        )
        if not application:
            await message.reply(f"❌ Заявка <code>#{application_id}</code> не найдена", parse_mode="HTML")
            return
        if application.status != "pending":
            await message.reply(f"⚠️ Заявка <code>#{application_id}</code> уже обработана", parse_mode="HTML")
            return

        existing_approved = await session.scalar(
            select(AmbassadorApplication).where(
                (AmbassadorApplication.user_id == application.user_id)
                & (AmbassadorApplication.status == "approved")
                & (AmbassadorApplication.id != application.id)
            )
        )

        if existing_approved:
            existing_approved.full_name = application.full_name
            existing_approved.age = application.age
            existing_approved.institution = application.institution
            existing_approved.city = application.city
            existing_approved.contact = application.contact
            existing_approved.role = application.role
            existing_approved.reviewed_at = datetime.utcnow()
            application.status = "merged"
            application.reviewed_at = datetime.utcnow()
            notify_text = (
                f"✅ <b>Ваш запрос на изменение данных/статуса посланника ЦУР одобрен!</b>\n\n"
                f"Актуальная роль: <i>{html.escape(str(application.role))}</i> 🌍"
            )
        else:
            application.status = "approved"
            application.reviewed_at = datetime.utcnow()
            notify_text = (
                f"🎉 <b>Поздравляем! Ваша заявка на статус посланника ЦУР одобрена!</b>\n\n"
                f"Роль: <i>{html.escape(str(application.role))}</i>\n\nМы свяжемся с вами для дальнейших инструкций. 🌍"
            )

        await session.commit()

        try:
            await bot.send_message(application.user_id, notify_text, parse_mode="HTML")
            await message.reply(f"✅ Заявка <code>#{application_id}</code> одобрена. Пользователь уведомлён.", parse_mode="HTML")
        except Exception as e:
            await message.reply(f"⚠️ Заявка одобрена, но не удалось уведомить: {html.escape(str(e))}", parse_mode="HTML")


@router.message(Command("reject"), F.func(is_admin))
async def reject_ambassador(message: Message, command: CommandObject, bot: Bot):
    if not command.args:
        await message.reply("❌ Формат: <code>/reject &lt;ID_заявки&gt; [причина]</code>", parse_mode="HTML")
        return
    parts = command.args.split(" ", 1)
    try:
        application_id = int(parts[0])
        reason = parts[1] if len(parts) > 1 else "Не указана"
    except ValueError:
        await message.reply("❌ Неверный формат ID заявки")
        return

    async with AsyncSessionLocal() as session:
        application = await session.scalar(
            select(AmbassadorApplication).where(AmbassadorApplication.id == application_id)
        )
        if not application:
            await message.reply(f"❌ Заявка <code>#{application_id}</code> не найдена", parse_mode="HTML")
            return
        if application.status != "pending":
            await message.reply(f"⚠️ Заявка <code>#{application_id}</code> уже обработана", parse_mode="HTML")
            return

        application.status = "rejected"
        application.reviewed_at = datetime.utcnow()
        await session.commit()

        try:
            await bot.send_message(
                application.user_id,
                f"📩 <b>Ваша заявка (<code>#{application_id}</code>) отклонена.</b>\n"
                f"Причина: <i>{html.escape(reason)}</i>",
                parse_mode="HTML"
            )
            await message.reply(f"✅ Заявка <code>#{application_id}</code> отклонена.", parse_mode="HTML")
        except Exception as e:
            await message.reply(f"⚠️ Заявка отклонена, но не удалось уведомить: {html.escape(str(e))}", parse_mode="HTML")


async def _build_applications_text() -> str:
    async with AsyncSessionLocal() as session:
        stmt = (
            select(AmbassadorApplication)
            .where(AmbassadorApplication.status != "merged")
            .order_by(AmbassadorApplication.created_at.desc())
            .limit(10)
        )
        apps = (await session.execute(stmt)).scalars().all()

    if not apps:
        return "📭 Нет заявок."

    text = "📋 <b>Последние заявки посланников:</b>\n\n"
    for app in apps:
        status_emoji = "⏳" if app.status == "pending" else "✅" if app.status == "approved" else "❌"
        text += (
            f"{status_emoji} <code>#{app.id}</code> | {html.escape(str(app.full_name))} | {html.escape(str(app.role))}\n"
            f"   Статус: {app.status} | Одобрить: <code>/approve {app.id}</code>\n\n"
        )
    text += "Отклонить: <code>/reject &lt;ID&gt; [причина]</code>"
    return text


@router.message(Command("applications"), F.func(is_admin))
async def list_applications(message: Message):
    text = await _build_applications_text()
    await message.answer(text, reply_markup=get_back_to_admin_kb(), parse_mode="HTML")
async def _build_activity_text() -> str:
    async with AsyncSessionLocal() as session:
        today = datetime.utcnow().date()
        today_activity = await session.scalar(
            select(func.count()).where(func.date(UserActivity.created_at) == today)
        ) or 0

        week_ago = datetime.utcnow() - timedelta(days=7)
        stmt = select(UserActivity.action, func.count()).where(
            UserActivity.created_at >= week_ago
        ).group_by(UserActivity.action)
        actions = (await session.execute(stmt)).all()

        translate = {
            "game": "🎮 Игры",
            "viewsdg": "📚 Просмотры ЦУР",
            "view_sdg": "📚 Просмотры ЦУР",
            "quiz": "📝 Квизы",
        }

        text = f"📊 <b>Активность за сегодня:</b> {today_activity}\n\n<b>За неделю:</b>\n"
        if actions:
            for action, count in actions:
                ru_action = translate.get(action, action)
                text += f"• {html.escape(str(ru_action))}: {count}\n"
        else:
            text += "Нет данных\n"
        return text


@router.message(Command("stats_activity"), F.func(is_admin))
async def stats_activity(message: Message):
    text = await _build_activity_text()
    await message.answer(text, reply_markup=get_back_to_admin_kb(), parse_mode="HTML")


@router.message(Command("stats_games_popular"), F.func(is_admin))
async def stats_games_popular(message: Message):
    async with AsyncSessionLocal() as session:
        stmt = select(UserActivity.details, func.count()).where(
            UserActivity.action == "game"
        ).group_by(UserActivity.details).order_by(func.count().desc())
        rows = (await session.execute(stmt)).all()

        if not rows:
            await message.answer("📭 Нет данных об играх.", reply_markup=get_back_to_admin_kb())
            return

        text = "🎮 <b>Популярность игр:</b>\n\n"
        for details, count in rows:
            text += f"• {html.escape(str(details))}: {count} запусков\n"

        await message.answer(text, reply_markup=get_back_to_admin_kb(), parse_mode="HTML")


@router.message(Command("stats_popular"), F.func(is_admin))
async def stats_popular(message: Message):
    async with AsyncSessionLocal() as session:
        stmt = select(UserActivity.target_id, func.count()).where(
            UserActivity.action == "view_sdg"
        ).group_by(UserActivity.target_id).order_by(func.count().desc()).limit(5)
        rows = (await session.execute(stmt)).all()

        if not rows:
            await message.answer("📭 Нет данных о просмотрах ЦУР", reply_markup=get_back_to_admin_kb())
            return

        text = "🏆 <b>Топ-5 популярных ЦУР:</b>\n\n"
        for target_id, count in rows:
            text += f"ЦУР {target_id}: {count} просмотров\n"
        await message.answer(text, reply_markup=get_back_to_admin_kb(), parse_mode="HTML")


@router.callback_query(F.data == "admin_export_feedback", F.func(is_admin_cb))
async def cb_export_feedback(callback: CallbackQuery):
    await callback.message.edit_text("⏳ Готовлю файл отзывов...")
    async with AsyncSessionLocal() as session:
        feedbacks = (await session.execute(select(Feedback).order_by(Feedback.created_at.desc()))).scalars().all()

    if not feedbacks:
        await callback.message.edit_text("📭 Нет данных для выгрузки", reply_markup=get_admin_help_kb())
        return

    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")
    writer.writerow(["id", "user_id", "sdg_id", "usefulness", "interest", "clarity", "comment", "created_at"])
    for f in feedbacks:
        writer.writerow([f.id, f.user_id, f.sdg_id, f.usefulness, f.interest, f.clarity, f.comment, f.created_at])

    file = BufferedInputFile(output.getvalue().encode("utf-8-sig"), filename="feedback.csv")
    await callback.message.answer_document(file, caption="📊 Выгрузка обратной связи готова!")
    await callback.message.edit_text("✅ Файл отправлен выше.", reply_markup=get_admin_help_kb())
    await callback.answer()


@router.callback_query(F.data == "admin_export_db", F.func(is_admin_cb))
async def cb_export_db(callback: CallbackQuery):
    await callback.message.edit_text("⏳ Собираю базу данных в ZIP-архив...")
    zip_buffer = io.BytesIO()
    tables = [
        (User, "users"),
        (Question, "questions"),
        (QuizResult, "quiz_results"),
        (GameResult, "game_results"),
        (AmbassadorApplication, "ambassadors"),
        (Feedback, "feedback"),
        (UserActivity, "user_activity"),
        (VideoContest, "video_contest"),
    ]

    async with AsyncSessionLocal() as session:
        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
            for model, filename in tables:
                rows = (await session.execute(select(model))).scalars().all()
                if not rows:
                    continue

                columns = [c.name for c in model.__table__.columns]
                csv_buffer = io.StringIO()
                writer = csv.writer(csv_buffer, delimiter=";")
                writer.writerow(columns)

                for row in rows:
                    row_data = [getattr(row, col) for col in columns]
                    writer.writerow(row_data)

                zip_file.writestr(f"{filename}.csv", csv_buffer.getvalue().encode("utf-8-sig"))

    zip_buffer.seek(0)
    file = BufferedInputFile(zip_buffer.read(), filename="database_export.zip")
    await callback.message.answer_document(file, caption="🗄 Полная выгрузка БД готова!")
    await callback.message.edit_text("✅ Архив отправлен выше.", reply_markup=get_admin_help_kb())
    await callback.answer()
@router.callback_query(F.data == "admin_show_apps", F.func(is_admin_cb))
async def cb_show_apps(callback: CallbackQuery):
    text = await _build_applications_text()
    await callback.message.edit_text(text, reply_markup=get_back_to_admin_kb(), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "admin_show_stats", F.func(is_admin_cb))
async def cb_show_stats(callback: CallbackQuery):
    text = await _build_activity_text()
    await callback.message.edit_text(text, reply_markup=get_back_to_admin_kb(), parse_mode="HTML")
    await callback.answer()


# ---------- СПИСОК НЕОТВЕЧЕННЫХ ВОПРОСОВ С КНОПКАМИ ОТВЕТА ----------
async def show_pending_questions_list(message: Message, edit: bool = False):
    try:
        async with AsyncSessionLocal() as session:
            stmt = select(Question).where(Question.status == "pending").order_by(Question.created_at.asc())
            questions = (await session.execute(stmt)).scalars().all()

        if not questions:
            text = "✅ <b>Отлично! Неотвеченных вопросов нет.</b>"
            if edit:
                await message.edit_text(text, reply_markup=get_back_to_admin_kb(), parse_mode="HTML")
            else:
                await message.answer(text, reply_markup=get_back_to_admin_kb(), parse_mode="HTML")
            return

        builder = InlineKeyboardBuilder()
        text = f"📋 <b>Вопросы без ответа ({len(questions)}):</b>\n\n"
        for q in questions:
            safe_name = html.escape(str(q.user_name))
            short_text = q.text[:70] + "..." if len(q.text) > 70 else q.text
            safe_text = html.escape(str(short_text))

            block = (
                f"❓ <code>#{q.id}</code> | От: {safe_name}\n"
                f"📝 <i>{safe_text}</i>\n"
                f"─────────────────\n"
            )
            if len(text) + len(block) > 3600:
                break
            text += block
            builder.row(
                InlineKeyboardButton(text=f"✍️ Ответить #{q.id}", callback_data=f"reply_q_{q.id}")
            )

        builder.row(InlineKeyboardButton(text="◀️ Назад в админ-меню", callback_data="admin_back_to_help"))

        if edit:
            await message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="HTML")
        else:
            await message.answer(text, reply_markup=builder.as_markup(), parse_mode="HTML")

    except Exception as e:
        print(f"ОШИБКА ВЫВОДА ВОПРОСОВ: {e}")
        await message.answer("❌ Произошла ошибка при загрузке списка вопросов.", reply_markup=get_back_to_admin_kb())


@router.callback_query(F.data == "admin_pending_questions", F.func(is_admin_cb))
async def cb_pending_questions(callback: CallbackQuery):
    await show_pending_questions_list(callback.message, edit=True)
    await callback.answer()


@router.callback_query(F.data == "admin_modules", F.func(is_admin_cb))
async def show_modules(callback: CallbackQuery):
    async with AsyncSessionLocal() as session:
        settings = await session.scalar(select(BotSettings).where(BotSettings.id == 1))
        if not settings:
            settings = BotSettings(id=1, is_contest_active=True)
            session.add(settings)
            await session.commit()
        status = "🟢 ВКЛЮЧЕН" if settings.is_contest_active else "🔴 ВЫКЛЮЧЕН"

    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text=f"Конкурс видео/фото: {status}", callback_data="toggle_contest"))
    builder.row(InlineKeyboardButton(text="◀️ Назад", callback_data="admin_back_to_help"))

    await callback.message.edit_text(
        "⚙️ <b>Настройки модулей</b>\n\nНажмите на модуль, чтобы включить или выключить его.",
        reply_markup=builder.as_markup(),
        parse_mode="HTML"
    )
    await callback.answer()


@router.callback_query(F.data == "toggle_contest", F.func(is_admin_cb))
async def toggle_contest(callback: CallbackQuery):
    async with AsyncSessionLocal() as session:
        settings = await session.scalar(select(BotSettings).where(BotSettings.id == 1))
        if not settings:
            settings = BotSettings(id=1, is_contest_active=True)
            session.add(settings)
        settings.is_contest_active = not settings.is_contest_active
        await session.commit()
    await show_modules(callback)


@router.callback_query(F.data == "admin_broadcast", F.func(is_admin_cb))
async def start_broadcast(callback: CallbackQuery, state: FSMContext):
    await state.set_state(BroadcastState.waiting_for_message)
    await callback.message.edit_text(
        "📢 <b>Режим рассылки</b>\n\n"
        "Отправьте мне сообщение (текст, фото, видео или файл), которое нужно разослать всем пользователям бота.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardBuilder().row(
            InlineKeyboardButton(text="❌ Отмена", callback_data="admin_back_to_help")
        ).as_markup()
    )
    await callback.answer()


@router.message(BroadcastState.waiting_for_message, Command("cancel"), F.func(is_admin))
async def cancel_broadcast(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("❌ Рассылка отменена.", reply_markup=get_admin_help_kb())


@router.message(BroadcastState.waiting_for_message, ~(F.text & F.text.startswith("/")), F.func(is_admin))
async def process_broadcast(message: Message, state: FSMContext, bot: Bot):
    await state.clear()

    async with AsyncSessionLocal() as session:
        user_ids = (await session.execute(select(User.id))).scalars().all()

    if not user_ids:
        await message.answer("📭 В базе нет пользователей.", reply_markup=get_admin_help_kb())
        return

    status_msg = await message.answer(f"⏳ Начинаю рассылку для {len(user_ids)} пользователей...")

    success = 0
    failed = 0

    for user_id in user_ids:
        try:
            await bot.copy_message(
                chat_id=user_id,
                from_chat_id=message.chat.id,
                message_id=message.message_id
            )
            success += 1
        except Exception as e:
            print(f"❌ Ошибка рассылки для {user_id}: {type(e).__name__} - {e}")
            failed += 1

        await asyncio.sleep(0.05)

    await status_msg.edit_text(
        f"✅ <b>Рассылка завершена!</b>\n\n"
        f"Успешно доставлено: {success}\n"
        f"Ошибок (заблокировали бота): {failed}",
        parse_mode="HTML",
        reply_markup=get_admin_help_kb()
    )
