from aiogram.types import InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder


def get_contest_start_kb():
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="◀️ В главное меню", callback_data="back_to_main_menu"))
    return builder.as_markup()


def get_contest_admin_kb(contest_id: int):
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✅ Принять", callback_data=f"contest_approve_{contest_id}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data=f"contest_reject_{contest_id}")
    )
    return builder.as_markup()


def get_jury_kb(contest_id: int, index: int, total: int):
    builder = InlineKeyboardBuilder()

    star_buttons = [
        InlineKeyboardButton(text=f"{score}⭐", callback_data=f"jury_vote_{contest_id}_{score}_{index}")
        for score in range(1, 6)
    ]
    builder.row(*star_buttons)

    nav_buttons = []
    if index > 0:
        nav_buttons.append(InlineKeyboardButton(text="⬅️ Пред.", callback_data=f"jury_page_{index - 1}"))
    nav_buttons.append(InlineKeyboardButton(text=f"{index + 1} / {total}", callback_data="jury_noop"))
    if index < total - 1:
        nav_buttons.append(InlineKeyboardButton(text="След. ➡️", callback_data=f"jury_page_{index + 1}"))
    builder.row(*nav_buttons)

    builder.row(InlineKeyboardButton(text="🏆 Таблица лидеров", callback_data="jury_leaderboard"))
    builder.row(InlineKeyboardButton(text="◀️ Назад в админ-меню", callback_data="admin_back_to_help"))
    return builder.as_markup()


def get_leaderboard_kb():
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="📢 Разослать участникам конкурса", callback_data="jury_notify_participants"))
    builder.row(InlineKeyboardButton(text="📣 Разослать всем пользователям", callback_data="jury_notify_all"))
    builder.row(InlineKeyboardButton(text="◀️ Вернуться к оценке работ", callback_data="jury_page_0"))
    builder.row(InlineKeyboardButton(text="🏠 В админ-меню", callback_data="admin_back_to_help"))
    return builder.as_markup()
