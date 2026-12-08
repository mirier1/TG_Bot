import html
import asyncio
from aiogram import Router, F, Bot
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.enums import ParseMode
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError

from database import AsyncSessionLocal
from models import VideoContest, ContestVote, BotSettings, User
from keyboards.contest_kb import (
    get_contest_start_kb,
    get_contest_admin_kb,
    get_jury_kb,
    get_leaderboard_kb,
)
from keyboards.main_menu_kb import get_main_kb
from keyboards.admin_kb import get_admin_help_kb
from config import ADMIN_CHAT_ID, ADMIN_IDS

router = Router()


class ContestForm(StatesGroup):
    waiting_media = State()
    waiting_description = State()


def is_admin_cb(callback: CallbackQuery) -> bool:
    return callback.from_user.id in ADMIN_IDS


@router.callback_query(F.data == "menu_contest")
async def start_contest(callback: CallbackQuery, state: FSMContext):
    async with AsyncSessionLocal() as session:
        settings = await session.scalar(select(BotSettings).where(BotSettings.id == 1))
        if settings and not settings.is_contest_active:
            text = (
                "🎥 <b>Конкурс «Я есть ЦУР»</b>\n\n"
                "😔 К сожалению, приём работ на конкурс уже завершён.\n"
                "Следите за новостями, мы обязательно объявим о новом этапе!"
            )
            try:
                await callback.message.edit_text(text, reply_markup=get_contest_start_kb(), parse_mode=ParseMode.HTML)
            except Exception:
                await callback.message.answer(text, reply_markup=get_contest_start_kb(), parse_mode=ParseMode.HTML)
            await callback.answer()
            return

    await state.clear()
    await state.set_state(ContestForm.waiting_media)
    text = (
        "🎥 <b>Конкурс «Я есть ЦУР»</b>\n\n"
        "Пришлите вашу работу сюда — это может быть <b>фотография</b>, <b>видео</b> или <b>файл</b>, "
        "посвящённые одной из 17 Целей устойчивого развития."
    )
    try:
        await callback.message.edit_text(text, reply_markup=get_contest_start_kb(), parse_mode=ParseMode.HTML)
    except Exception:
        await callback.message.answer(text, reply_markup=get_contest_start_kb(), parse_mode=ParseMode.HTML)
    await callback.answer()


@router.callback_query(F.data == "contest_upload")
async def handle_old_upload_button(callback: CallbackQuery):
    await callback.answer(
        "Просто отправьте фото, видео или файл следующим сообщением в чат.",
        show_alert=True
    )


@router.message(ContestForm.waiting_media, F.photo | F.video | F.document)
async def process_media(message: Message, state: FSMContext):
    if message.photo:
        media_type = "photo"
        file_id = message.photo[-1].file_id
    elif message.video:
        media_type = "video"
        file_id = message.video.file_id
    else:
        media_type = "document"
        file_id = message.document.file_id

    await state.update_data(media_type=media_type, video_file_id=file_id)
    await state.set_state(ContestForm.waiting_description)
    await message.answer(
        "✅ Работа получена!\n\n"
        "Теперь напишите небольшой комментарий или описание к вашей работе.",
        reply_markup=get_contest_start_kb()
    )


@router.message(ContestForm.waiting_media)
async def wrong_media_format(message: Message):
    await message.answer(
        "❌ Пожалуйста, отправьте фотографию, видео или документ.",
        reply_markup=get_contest_start_kb()
    )
@router.message(ContestForm.waiting_description)
async def process_description(message: Message, state: FSMContext, bot: Bot):
    if not message.text or len(message.text.strip()) < 3:
        await message.answer("❌ Пожалуйста, отправьте текстовый комментарий (минимум 3 символа).")
        return

    data = await state.get_data()
    file_id = data.get("video_file_id")
    media_type = data.get("media_type", "video")
    if not file_id:
        await state.clear()
        await message.answer("❌ Сессия устарела. Начните загрузку заново.", reply_markup=get_main_kb())
        return

    raw_user = message.from_user.username or message.from_user.first_name or "Пользователь"
    safe_user = html.escape(raw_user)
    clean_desc = message.text.strip()[:1000]
    safe_comment = html.escape(clean_desc)

    async with AsyncSessionLocal() as session:
        contest_entry = VideoContest(
            user_id=message.from_user.id,
            username=raw_user,
            media_type=media_type,
            video_file_id=file_id,
            description=clean_desc
        )
        session.add(contest_entry)
        await session.flush()

        type_label = "🖼 Фото" if media_type == "photo" else "🎬 Видео" if media_type == "video" else "📎 Файл"
        admin_text = (
            f"{type_label} <b>Новая заявка на конкурс!</b>\n\n"
            f"<b>ID заявки:</b> {contest_entry.id}\n"
            f"<b>От:</b> @{safe_user} (ID: <code>{message.from_user.id}</code>)\n"
            f"<b>Комментарий:</b> {safe_comment}\n"
        )

        if media_type == "photo":
            await bot.send_photo(
                chat_id=ADMIN_CHAT_ID,
                photo=file_id,
                caption=admin_text,
                reply_markup=get_contest_admin_kb(contest_entry.id),
                parse_mode=ParseMode.HTML
            )
        elif media_type == "video":
            try:
                await bot.send_video(
                    chat_id=ADMIN_CHAT_ID,
                    video=file_id,
                    caption=admin_text,
                    reply_markup=get_contest_admin_kb(contest_entry.id),
                    parse_mode=ParseMode.HTML
                )
            except Exception:
                await bot.send_document(
                    chat_id=ADMIN_CHAT_ID,
                    document=file_id,
                    caption=admin_text,
                    reply_markup=get_contest_admin_kb(contest_entry.id),
                    parse_mode=ParseMode.HTML
                )
        else:
            await bot.send_document(
                chat_id=ADMIN_CHAT_ID,
                document=file_id,
                caption=admin_text,
                reply_markup=get_contest_admin_kb(contest_entry.id),
                parse_mode=ParseMode.HTML
            )

        await session.commit()

    await state.clear()
    await message.answer(
        "🎉 <b>Спасибо! Ваша работа отправлена на рассмотрение жюри.</b>\n\n<b>Главное меню:</b>",
        reply_markup=get_main_kb(),
        parse_mode=ParseMode.HTML
    )


@router.callback_query(F.data.startswith("contest_approve_"), F.func(is_admin_cb))
async def approve_contest(callback: CallbackQuery, bot: Bot):
    contest_id = int(callback.data.split("_")[2])

    async with AsyncSessionLocal() as session:
        entry = await session.scalar(select(VideoContest).where(VideoContest.id == contest_id))
        if entry:
            entry.status = "approved"
            await session.commit()

            safe_old = html.escape(callback.message.caption or "")
            await callback.message.edit_caption(
                caption=safe_old + "\n\n✅ <b>СТАТУС: ПРИНЯТО В ФИНАЛ</b>",
                parse_mode=ParseMode.HTML,
                reply_markup=None
            )
            try:
                await bot.send_message(
                    entry.user_id,
                    "🎉 Поздравляем! Ваша работа прошла модерацию и участвует в голосовании жюри конкурса «Я есть ЦУР»!"
                )
            except Exception:
                pass
    await callback.answer("Работа принята!")


@router.callback_query(F.data.startswith("contest_reject_"), F.func(is_admin_cb))
async def reject_contest(callback: CallbackQuery, bot: Bot):
    contest_id = int(callback.data.split("_")[2])

    async with AsyncSessionLocal() as session:
        entry = await session.scalar(select(VideoContest).where(VideoContest.id == contest_id))
        if entry:
            entry.status = "rejected"
            await session.commit()

            safe_old = html.escape(callback.message.caption or "")
            await callback.message.edit_caption(
                caption=safe_old + "\n\n❌ <b>СТАТУС: ОТКЛОНЕНО</b>",
                parse_mode=ParseMode.HTML,
                reply_markup=None
            )
            try:
                await bot.send_message(
                    entry.user_id,
                    "📩 К сожалению, ваша работа не прошла модерацию в конкурсе «Я есть ЦУР»."
                )
            except Exception:
                pass
    await callback.answer("Работа отклонена")
async def _render_jury_card(callback: CallbackQuery, bot: Bot, index: int):
    async with AsyncSessionLocal() as session:
        stmt = select(VideoContest).where(VideoContest.status == "approved").order_by(VideoContest.id.asc())
        entries = (await session.execute(stmt)).scalars().all()

        if not entries:
            text = "📭 <b>Нет одобренных работ для оценки.</b>\nСначала примите работы участников в чате модерации."
            try:
                await callback.message.edit_text(
                    text,
                    reply_markup=get_admin_help_kb(),
                    parse_mode=ParseMode.HTML
                )
            except Exception:
                await callback.message.answer(
                    text,
                    reply_markup=get_admin_help_kb(),
                    parse_mode=ParseMode.HTML
                )
            return

        total = len(entries)
        index = max(0, min(index, total - 1))
        entry = entries[index]

        stats_stmt = select(func.count(ContestVote.id), func.avg(ContestVote.score)).where(
            ContestVote.contest_id == entry.id
        )
        votes_count, avg_score = (await session.execute(stats_stmt)).one()
        votes_count = votes_count or 0
        avg_str = f"{avg_score:.2f}" if avg_score else "0.00"

        user_vote_stmt = select(ContestVote.score).where(
            (ContestVote.contest_id == entry.id) &
            (ContestVote.admin_id == callback.from_user.id)
        )
        user_vote = await session.scalar(user_vote_stmt)

    safe_author = html.escape(str(entry.username or f"ID {entry.user_id}"))
    safe_desc = html.escape(str(entry.description or "Без описания"))
    vote_status = f"Ваша оценка: <b>{user_vote}⭐</b> (голос учтён)" if user_vote else "Вы ещё не голосовали"

    caption = (
        f"🏆 <b>Жюри конкурса «Я есть ЦУР»</b>\n"
        f"Работа <b>#{entry.id}</b> ({index + 1} из {total})\n\n"
        f"👤 <b>Автор:</b> @{safe_author}\n"
        f"📝 <b>Описание:</b> {safe_desc}\n\n"
        f"📊 <b>Средний балл:</b> {avg_str}⭐ (голосов: {votes_count})\n"
        f"🗳 {vote_status}"
    )
    kb = get_jury_kb(entry.id, index, total, user_vote)

    try:
        await callback.message.delete()
    except Exception:
        pass

    m_type = getattr(entry, "media_type", "video") or "video"
    if m_type == "photo":
        await bot.send_photo(
            chat_id=callback.message.chat.id,
            photo=entry.video_file_id,
            caption=caption,
            reply_markup=kb,
            parse_mode=ParseMode.HTML
        )
    elif m_type == "video":
        try:
            await bot.send_video(
                chat_id=callback.message.chat.id,
                video=entry.video_file_id,
                caption=caption,
                reply_markup=kb,
                parse_mode=ParseMode.HTML
            )
        except Exception:
            await bot.send_document(
                chat_id=callback.message.chat.id,
                document=entry.video_file_id,
                caption=caption,
                reply_markup=kb,
                parse_mode=ParseMode.HTML
            )
    else:
        await bot.send_document(
            chat_id=callback.message.chat.id,
            document=entry.video_file_id,
            caption=caption,
            reply_markup=kb,
            parse_mode=ParseMode.HTML
        )


@router.callback_query(F.data == "jury_noop", F.func(is_admin_cb))
async def jury_noop(callback: CallbackQuery):
    await callback.answer()


@router.callback_query(F.data.startswith("jury_page_"), F.func(is_admin_cb))
async def jury_page_handler(callback: CallbackQuery, bot: Bot):
    index = int(callback.data.split("_")[2])
    await _render_jury_card(callback, bot, index)
    await callback.answer()


@router.callback_query(F.data.startswith("jury_vote_"), F.func(is_admin_cb))
async def jury_vote_handler(callback: CallbackQuery, bot: Bot):
    parts = callback.data.split("_")
    contest_id = int(parts[2])
    score = int(parts[3])
    index = int(parts[4])

    if not (1 <= score <= 5):
        await callback.answer("❌ Некорректная оценка", show_alert=True)
        return

    async with AsyncSessionLocal() as session:
        existing = await session.scalar(
            select(ContestVote).where(
                (ContestVote.contest_id == contest_id) &
                (ContestVote.admin_id == callback.from_user.id)
            )
        )
        if existing:
            await callback.answer(
                f"⚠️ Вы уже оценили эту работу на {existing.score}⭐. Повторное голосование запрещено!",
                show_alert=True
            )
            return

        vote = ContestVote(
            contest_id=contest_id,
            admin_id=callback.from_user.id,
            score=score
        )
        session.add(vote)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            await callback.answer("⚠️ Ваш голос уже был учтён ранее.", show_alert=True)
            return

    await callback.answer(f"✅ Ваша оценка {score}⭐ принята!", show_alert=True)
    await _render_jury_card(callback, bot, index)


async def _build_leaderboard_data():
    async with AsyncSessionLocal() as session:
        stmt = (
            select(
                VideoContest.id,
                VideoContest.user_id,
                VideoContest.username,
                VideoContest.description,
                func.count(ContestVote.id).label("votes"),
                func.coalesce(func.avg(ContestVote.score), 0).label("avg_score"),
                func.coalesce(func.sum(ContestVote.score), 0).label("total_score"),
            )
            .outerjoin(ContestVote, ContestVote.contest_id == VideoContest.id)
            .where(VideoContest.status == "approved")
            .group_by(VideoContest.id)
            .order_by(func.coalesce(func.avg(ContestVote.score), 0).desc(), func.count(ContestVote.id).desc())
        )
        rows = (await session.execute(stmt)).all()
    return rows


def _format_leaderboard_text(rows, public: bool = False) -> str:
    if not rows:
        return "📭 Пока нет одобренных работ в таблице лидеров."

    medals = ["🥇", "🥈", "🥉"]
    header = (
        "🏆 <b>Итоги конкурса «Я есть ЦУР»!</b>\n\n"
        if public
        else "🏆 <b>Таблица лидеров конкурса «Я есть ЦУР»:</b>\n\n"
    )
    lines = [header]

    limit = 5 if public else 15
    for idx, row in enumerate(rows[:limit]):
        medal = medals[idx] if idx < 3 else f"{idx + 1}."
        author = html.escape(str(row.username or f"Участник #{row.id}"))
        avg_val = float(row.avg_score)
        if public:
            lines.append(f"{medal} <b>@{author}</b> (работа #{row.id}) — <b>{avg_val:.2f}⭐</b>")
        else:
            lines.append(
                f"{medal} <b>#{row.id}</b> | @{author} — <b>{avg_val:.2f}⭐</b> "
                f"(голосов: {row.votes}, сумма: {row.total_score})"
            )

    if public:
        lines.append("\n🎉 Благодарим всех за участие и вклад в достижение Целей устойчивого развития! 🌍")

    return "\n".join(lines)


@router.callback_query(F.data == "jury_leaderboard", F.func(is_admin_cb))
async def show_leaderboard(callback: CallbackQuery):
    rows = await _build_leaderboard_data()
    text = _format_leaderboard_text(rows, public=False)

    try:
        await callback.message.delete()
    except Exception:
        pass

    await callback.message.answer(
        text,
        reply_markup=get_leaderboard_kb(),
        parse_mode=ParseMode.HTML
    )
    await callback.answer()


@router.callback_query(F.data.in_({"jury_notify_participants", "jury_notify_all"}), F.func(is_admin_cb))
async def broadcast_contest_results(callback: CallbackQuery, bot: Bot):
    target_participants_only = callback.data == "jury_notify_participants"
    rows = await _build_leaderboard_data()
    if not rows:
        await callback.answer("❌ Нет данных для рассылки результатов.", show_alert=True)
        return

    public_text = _format_leaderboard_text(rows, public=True)
    places = {row.user_id: (idx + 1, float(row.avg_score)) for idx, row in enumerate(rows)}

    async with AsyncSessionLocal() as session:
        if target_participants_only:
            user_ids = list(set((await session.execute(select(VideoContest.user_id))).scalars().all()))
        else:
            user_ids = list((await session.execute(select(User.id))).scalars().all())

    if not user_ids:
        await callback.answer("📭 Список получателей пуст.", show_alert=True)
        return

    status_msg = await callback.message.edit_text(
        f"⏳ Запускаю таргетную рассылку итогов ({len(user_ids)} получателей)..."
    )

    success = 0
    failed = 0
    for uid in user_ids:
        personal_header = ""
        if uid in places:
            place_num, score_val = places[uid]
            personal_header = f"🎯 <b>Ваш результат в конкурсе: {place_num}-е место ({score_val:.2f}⭐)</b>\n\n"

        try:
            await bot.send_message(
                chat_id=uid,
                text=personal_header + public_text,
                parse_mode=ParseMode.HTML
            )
            success += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)

    audience_label = "участникам конкурса" if target_participants_only else "всем пользователям"
    await status_msg.edit_text(
        f"✅ <b>Рассылка итогов ({audience_label}) завершена!</b>\n\n"
        f"Доставлено: {success}\n"
        f"Не доставлено: {failed}",
        reply_markup=get_leaderboard_kb(),
        parse_mode=ParseMode.HTML
    )
    await callback.answer()
