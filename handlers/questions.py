from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.enums import ParseMode
from aiogram.utils.keyboard import InlineKeyboardBuilder
import html

from database import AsyncSessionLocal
from models import Question
from keyboards.main_menu_kb import get_main_kb
from handlers.states.question_states import QuestionForm
from config import ADMIN_CHAT_ID

router = Router()


def get_question_cancel_kb():
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="❌ Отменить вопрос", callback_data="question_cancel"))
    return builder.as_markup()


def get_after_question_kb():
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="❓ Задать ещё вопрос", callback_data="menu_question"))
    builder.row(InlineKeyboardButton(text="🏠 В главное меню", callback_data="back_to_main_menu"))
    return builder.as_markup()


@router.callback_query(F.data == "menu_question")
async def ask_question_start(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(QuestionForm.text)
    text = (
        "📝 <b>Задайте вопрос эксперту</b>\n\n"
        "Напишите ваш вопрос одним сообщением, и мы отправим его специалисту.\n"
        "Ответ придёт в этом же чате."
    )
    try:
        await callback.message.edit_text(
            text,
            reply_markup=get_question_cancel_kb(),
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        await callback.message.answer(
            text,
            reply_markup=get_question_cancel_kb(),
            parse_mode=ParseMode.HTML,
        )
    await callback.answer()


@router.callback_query(F.data == "question_cancel")
async def cancel_question_cb(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        await callback.message.edit_text(
            "❌ Вопрос отменён.\n\nГлавное меню:",
            reply_markup=get_main_kb()
        )
    except Exception:
        await callback.message.answer(
            "❌ Вопрос отменён.\n\nГлавное меню:",
            reply_markup=get_main_kb()
        )
    await callback.answer()


@router.message(Command("cancel"))
async def cancel_question(message: Message, state: FSMContext):
    await state.clear()

    if message.chat.id == ADMIN_CHAT_ID:
        from keyboards.admin_kb import get_admin_help_kb
        await message.answer(
            "❌ Действие отменено.",
            reply_markup=get_admin_help_kb()
        )
        return

    await message.answer(
        "❌ Действие отменено.\n\nГлавное меню:",
        reply_markup=get_main_kb()
    )


@router.message(QuestionForm.text)
async def process_question(message: Message, state: FSMContext, bot):
    if not ADMIN_CHAT_ID:
        await message.answer("❌ Системная ошибка: админ-чат не настроен")
        return

    if not message.text or len(message.text.strip()) < 5:
        await message.answer(
            "❌ Вопрос слишком короткий. Минимум 5 символов текста.\nПопробуйте ещё раз:",
            reply_markup=get_question_cancel_kb()
        )
        return

    clean_text = message.text.strip()
    raw_user = message.from_user.username or message.from_user.first_name or "Пользователь"

    async with AsyncSessionLocal() as session:
        question = Question(
            user_id=message.from_user.id,
            user_name=raw_user,
            message_id=message.message_id,
            text=clean_text
        )
        session.add(question)
        await session.flush()

        reply_btn_kb = InlineKeyboardBuilder().row(
            InlineKeyboardButton(
                text=f"✍️ Ответить на вопрос #{question.id}",
                callback_data=f"reply_q_{question.id}"
            )
        ).as_markup()

        admin_msg = await bot.send_message(
            ADMIN_CHAT_ID,
            f"❓ <b>Вопрос</b> <code>#{question.id}</code>\n"
            f"<b>От:</b> {html.escape(raw_user)} (ID: <code>{question.user_id}</code>)\n"
            f"<b>Время:</b> {question.created_at.strftime('%H:%M %d.%m.%Y')}\n"
            f"─────────────────\n"
            f"{html.escape(clean_text)}",
            reply_markup=reply_btn_kb,
            parse_mode=ParseMode.HTML
        )

        question.admin_chat_message_id = admin_msg.message_id
        await session.commit()

    await state.clear()
    await message.answer(
        "✅ <b>Ваш вопрос отправлен эксперту!</b>\n"
        "Ответ придёт в этом чате.",
        reply_markup=get_after_question_kb(),
        parse_mode=ParseMode.HTML
    )
