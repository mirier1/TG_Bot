from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton
from aiogram.enums import ParseMode
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy import select

from keyboards.main_menu_kb import get_main_kb
from utils.constants import SDG_TITLES, SHORT_SDG_TITLES
from keyboards.sdg_keyboards import get_sdg_list_kb, get_sdg_detail_kb, get_sdg_more_kb
from services.analytics import log_activity
from database import AsyncSessionLocal
from models import User, SDGContent
from utils.security import parse_sdg_id

router = Router()


async def _get_sdg_text(user_id: int, sdg_num: int) -> str:
    async with AsyncSessionLocal() as session:
        user = await session.scalar(select(User).where(User.id == user_id))
        age_group = user.age_group if user else "all"

        stmt = select(SDGContent).where(
            (SDGContent.sdg_id == sdg_num) &
            (SDGContent.age_group.in_([age_group, "all"]))
        ).order_by(SDGContent.age_group.desc())

        content = await session.scalar(stmt)

    short_title = SHORT_SDG_TITLES.get(sdg_num, f"ЦУР {sdg_num}")
    if content and content.description:
        return f"🌍 <b>ЦУР {sdg_num}. {short_title}</b>\n\n{content.description}"
    return f"🌍 <b>ЦУР {sdg_num}. {short_title}</b>\n\n📝 <i>Краткое описание скоро появится! Нажмите «Подробнее», чтобы узнать официальную формулировку цели.</i>"


@router.message(F.text == "📚 Цели устойчивого развития")
@router.callback_query(F.data == "menu_sdg")
async def show_sdg_list(update: Message | CallbackQuery):
    text = (
        "🌍 <b>Цели устойчивого развития</b>\n\n"
        "Выберите цель, чтобы узнать подробнее:"
    )
    if isinstance(update, CallbackQuery):
        try:
            await update.message.edit_text(
                text,
                reply_markup=get_sdg_list_kb(),
                parse_mode=ParseMode.HTML
            )
        except Exception:
            await update.message.answer(
                text,
                reply_markup=get_sdg_list_kb(),
                parse_mode=ParseMode.HTML
            )
        await update.answer()
    else:
        await update.answer(
            text,
            reply_markup=get_sdg_list_kb(),
            parse_mode=ParseMode.HTML
        )


@router.callback_query(F.data.startswith("sdg_"))
async def show_sdg_detail(callback: CallbackQuery):
    sdg_num = parse_sdg_id(callback.data.split("_")[1])
    if not sdg_num:
        await callback.answer("❌ Некорректный номер ЦУР", show_alert=True)
        return

    await log_activity(
        user_id=callback.from_user.id,
        action="view_sdg",
        target_id=sdg_num,
        details=f"sdg_{sdg_num}"
    )

    text = await _get_sdg_text(callback.from_user.id, sdg_num)
    await callback.message.edit_text(
        text,
        reply_markup=get_sdg_detail_kb(sdg_num),
        parse_mode=ParseMode.HTML
    )
    await callback.answer()


@router.callback_query(F.data == "back_to_sdg_list")
async def back_to_sdg_list_handler(callback: CallbackQuery):
    await show_sdg_list(callback)


@router.callback_query(F.data == "back_to_main_menu")
async def back_to_main_menu_handler(callback: CallbackQuery):
    try:
        await callback.message.edit_text(
            "Главное меню:",
            reply_markup=get_main_kb()
        )
    except Exception:
        await callback.message.answer(
            "Главное меню:",
            reply_markup=get_main_kb()
        )
    await callback.answer()


@router.callback_query(F.data.startswith("back_to_sdg_"))
async def back_to_lecture(callback: CallbackQuery):
    """Возврат к карточке ЦУР с полным меню"""
    sdg_num = parse_sdg_id(callback.data.split("_")[3])
    if not sdg_num:
        await callback.answer("❌ Некорректный номер ЦУР", show_alert=True)
        return

    text = await _get_sdg_text(callback.from_user.id, sdg_num)
    await callback.message.edit_text(
        text,
        reply_markup=get_sdg_detail_kb(sdg_num),
        parse_mode=ParseMode.HTML
    )
    await callback.answer()


@router.callback_query(F.data.startswith("video_"))
async def show_sdg_video(callback: CallbackQuery):
    """Обработчик кнопки 'Видео'"""
    sdg_num = parse_sdg_id(callback.data.split("_")[1])
    if not sdg_num:
        await callback.answer("❌ Некорректный номер ЦУР", show_alert=True)
        return

    async with AsyncSessionLocal() as session:
        user = await session.scalar(select(User).where(User.id == callback.from_user.id))
        age_group = user.age_group if user else "all"

        stmt = select(SDGContent).where(
            (SDGContent.sdg_id == sdg_num) &
            (SDGContent.age_group.in_([age_group, "all"]))
        ).order_by(SDGContent.age_group.desc())

        content = await session.scalar(stmt)

    if content and content.video_url:
        builder = InlineKeyboardBuilder()
        builder.row(InlineKeyboardButton(text="▶️ Смотреть видео", url=content.video_url))
        builder.row(InlineKeyboardButton(text="◀️ Назад к ЦУР", callback_data=f"back_to_sdg_{sdg_num}"))

        await callback.message.edit_text(
            f"🎥 <b>Видео по ЦУР {sdg_num}</b>\n\nНажмите на кнопку ниже, чтобы открыть ролик.",
            reply_markup=builder.as_markup(),
            parse_mode=ParseMode.HTML
        )
        await callback.answer()
    else:
        await callback.answer("🎥 Видео для этой ЦУР пока не добавлено администратором.", show_alert=True)


@router.callback_query(F.data.startswith("more_"))
async def show_sdg_more(callback: CallbackQuery):
    """Обработчик кнопки 'Подробнее' — заменяет существующее сообщение с кнопкой возврата"""
    sdg_num = parse_sdg_id(callback.data.split("_")[1])
    if not sdg_num:
        await callback.answer("❌ Некорректный номер ЦУР", show_alert=True)
        return

    full_title = SDG_TITLES.get(sdg_num, f"ЦУР {sdg_num}")

    await callback.message.edit_text(
        f"📖 <b>Подробнее о Цели {sdg_num}</b>\n\n"
        f"<b>Официальная формулировка ООН:</b>\n"
        f"{full_title}\n\n"
        f"<i>Нажмите кнопку ниже, чтобы вернуться к карточке цели.</i>",
        reply_markup=get_sdg_more_kb(sdg_num),
        parse_mode=ParseMode.HTML
    )
    await callback.answer()
