import re
from aiogram import Router, F, html
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.enums import ParseMode

from database import AsyncSessionLocal
from models import AmbassadorApplication
from keyboards.main_menu_kb import get_main_kb
from config import ADMIN_CHAT_ID

router = Router()


class AmbassadorForm(StatesGroup):
    name = State()
    age = State()
    institution = State()
    city = State()
    contact = State()
    role = State()
    confirm = State()


ROLES = {
    "ambassador": "🏫 Амбассадор в школе",
    "lecturer": "📚 Волонтёр-лектор",
    "eco": "🌿 Эко-волонтёр"
}


def get_amb_cancel_kb():
    """Кнопка отмены анкеты на любом шаге"""
    return InlineKeyboardBuilder().row(
        InlineKeyboardButton(text="❌ Отменить заполнение", callback_data="amb_cancel")
    ).as_markup()


def _validate_full_name(text: str) -> tuple[bool, str]:
    clean = " ".join(text.strip().split())
    parts = clean.split(" ")
    if len(parts) < 2:
        return False, "Укажите имя и фамилию (минимум два слова через пробел)."
    if not re.fullmatch(r"[А-Яа-яЁёA-Za-z\s\-]{5,80}", clean):
        return False, "Имя и фамилия должны содержать только буквы, пробелы или дефис."
    return True, clean


def _validate_text_field(text: str, field_name: str, min_len: int = 2, max_len: int = 100) -> tuple[bool, str]:
    clean = " ".join(text.strip().split())
    if len(clean) < min_len or len(clean) > max_len:
        return False, f"Поле «{field_name}» должно быть от {min_len} до {max_len} символов."
    if not re.search(r"[А-Яа-яЁёA-Za-z]", clean):
        return False, f"Поле «{field_name}» должно содержать буквы, а не только цифры или символы."
    return True, clean


def _validate_contact(text: str) -> tuple[bool, str]:
    clean = text.strip()
    if re.fullmatch(r"@[A-Za-z0-9_]{5,32}", clean):
        return True, clean
    digits = re.sub(r"\D", "", clean)
    if 10 <= len(digits) <= 15 and re.fullmatch(r"[\+\d\s\-\(\)]{10,20}", clean):
        return True, clean
    return False, "Введите корректный @username в Telegram (от 5 символов) или номер телефона (например, +79991234567)."
@router.callback_query(F.data == "menu_ambassador")
async def start_ambassador_form(callback: CallbackQuery, state: FSMContext):
    """Начало формы 'Стать посланником'"""
    await state.clear()
    text = (
        "🎓 <b>Стать посланником ЦУР</b>\n\n"
        "Заполните анкету. Это займёт 2 минуты.\n\n"
        "<b>Шаг 1/6:</b> Введите ваши имя и фамилию:"
    )
    try:
        await callback.message.edit_text(
            text,
            reply_markup=get_amb_cancel_kb(),
            parse_mode=ParseMode.HTML
        )
    except Exception:
        await callback.message.answer(
            text,
            reply_markup=get_amb_cancel_kb(),
            parse_mode=ParseMode.HTML
        )
    await state.set_state(AmbassadorForm.name)
    await callback.answer()


@router.message(AmbassadorForm.name)
async def process_name(message: Message, state: FSMContext):
    """Шаг 1/6: Имя и фамилия"""
    if not message.text:
        await message.answer("❌ Пожалуйста, отправьте имя и фамилию текстом:", reply_markup=get_amb_cancel_kb())
        return

    is_ok, res = _validate_full_name(message.text)
    if not is_ok:
        await message.answer(f"❌ {res}\nПопробуйте ещё раз:", reply_markup=get_amb_cancel_kb())
        return

    await state.update_data(name=res)
    await message.answer(
        "<b>Шаг 2/6:</b> Введите ваш возраст (число от 7 до 100):",
        reply_markup=get_amb_cancel_kb(),
        parse_mode=ParseMode.HTML
    )
    await state.set_state(AmbassadorForm.age)


@router.message(AmbassadorForm.age)
async def process_age(message: Message, state: FSMContext):
    """Шаг 2/6: Возраст"""
    if not message.text:
        await message.answer("❌ Пожалуйста, введите возраст числом:", reply_markup=get_amb_cancel_kb())
        return

    try:
        age = int(message.text.strip())
        if age < 7 or age > 100:
            await message.answer(
                "❌ Возраст должен быть от 7 до 100 лет. Введите корректный возраст:",
                reply_markup=get_amb_cancel_kb()
            )
            return
    except ValueError:
        await message.answer("❌ Введите возраст целым числом (например, 16):", reply_markup=get_amb_cancel_kb())
        return

    await state.update_data(age=age)
    await message.answer(
        "<b>Шаг 3/6:</b> Введите название вашей школы или вуза:",
        reply_markup=get_amb_cancel_kb(),
        parse_mode=ParseMode.HTML
    )
    await state.set_state(AmbassadorForm.institution)


@router.message(AmbassadorForm.institution)
async def process_institution(message: Message, state: FSMContext):
    """Шаг 3/6: Учебное заведение"""
    if not message.text:
        await message.answer("❌ Пожалуйста, отправьте название текстом:", reply_markup=get_amb_cancel_kb())
        return

    is_ok, res = _validate_text_field(message.text, "Учебное заведение", min_len=2, max_len=120)
    if not is_ok:
        await message.answer(f"❌ {res}\nПопробуйте ещё раз:", reply_markup=get_amb_cancel_kb())
        return

    await state.update_data(institution=res)
    await message.answer(
        "<b>Шаг 4/6:</b> Введите ваш город:",
        reply_markup=get_amb_cancel_kb(),
        parse_mode=ParseMode.HTML
    )
    await state.set_state(AmbassadorForm.city)
@router.message(AmbassadorForm.city)
async def process_city(message: Message, state: FSMContext):
    """Шаг 4/6: Город"""
    if not message.text:
        await message.answer("❌ Пожалуйста, отправьте название города текстом:", reply_markup=get_amb_cancel_kb())
        return

    is_ok, res = _validate_text_field(message.text, "Город", min_len=2, max_len=60)
    if not is_ok:
        await message.answer(f"❌ {res}\nПопробуйте ещё раз:", reply_markup=get_amb_cancel_kb())
        return

    await state.update_data(city=res)

    builder = InlineKeyboardBuilder()
    for role_id, role_text in ROLES.items():
        builder.row(InlineKeyboardButton(
            text=role_text,
            callback_data=f"amb_role_{role_id}"
        ))
    builder.row(InlineKeyboardButton(text="❌ Отменить заполнение", callback_data="amb_cancel"))

    await message.answer(
        "<b>Шаг 5/6:</b> Выберите вашу роль:",
        reply_markup=builder.as_markup(),
        parse_mode=ParseMode.HTML
    )
    await state.set_state(AmbassadorForm.role)


@router.callback_query(AmbassadorForm.role, F.data.startswith("amb_role_"))
async def process_role(callback: CallbackQuery, state: FSMContext):
    """Шаг 5/6: Выбор роли"""
    role = callback.data.replace("amb_role_", "")
    if role not in ROLES:
        await callback.answer("❌ Некорректная роль", show_alert=True)
        return

    role_text = ROLES[role]
    await state.update_data(role=role, role_text=role_text)

    await callback.message.edit_text(
        f"✅ Выбрана роль: <b>{role_text}</b>\n\n"
        f"<b>Шаг 6/6:</b> Введите ваш контакт (@username в Telegram или номер телефона):",
        reply_markup=get_amb_cancel_kb(),
        parse_mode=ParseMode.HTML
    )
    await state.set_state(AmbassadorForm.contact)
    await callback.answer()


@router.message(AmbassadorForm.contact)
async def process_contact(message: Message, state: FSMContext):
    """Шаг 6/6: Контакт и экран подтверждения"""
    if not message.text:
        await message.answer("❌ Пожалуйста, отправьте контакт текстом:", reply_markup=get_amb_cancel_kb())
        return

    is_ok, res = _validate_contact(message.text)
    if not is_ok:
        await message.answer(f"❌ {res}", reply_markup=get_amb_cancel_kb())
        return

    await state.update_data(contact=res)
    data = await state.get_data()

    text = (
        f"📋 <b>Проверьте данные:</b>\n\n"
        f"<b>Имя:</b> {html.quote(data['name'])}\n"
        f"<b>Возраст:</b> {data['age']}\n"
        f"<b>Уч. заведение:</b> {html.quote(data['institution'])}\n"
        f"<b>Город:</b> {html.quote(data['city'])}\n"
        f"<b>Роль:</b> {html.quote(data['role_text'])}\n"
        f"<b>Контакт:</b> {html.quote(data['contact'])}\n\n"
        f"Всё верно?"
    )

    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✅ Да, отправить", callback_data="amb_confirm"),
        InlineKeyboardButton(text="✏️ Заполнить заново", callback_data="amb_restart")
    )
    builder.row(
        InlineKeyboardButton(text="❌ Отменить заполнение", callback_data="amb_cancel")
    )

    await message.answer(
        text,
        reply_markup=builder.as_markup(),
        parse_mode=ParseMode.HTML
    )
    await state.set_state(AmbassadorForm.confirm)


@router.callback_query(AmbassadorForm.confirm, F.data == "amb_confirm")
async def confirm_application(callback: CallbackQuery, state: FSMContext, bot):
    """Подтверждение, сохранение заявки и возврат в главное меню"""
    data = await state.get_data()
    if "name" not in data:
        await state.clear()
        await callback.message.edit_text("⚠️ Сессия анкеты устарела. Главное меню:", reply_markup=get_main_kb())
        await callback.answer()
        return

    async with AsyncSessionLocal() as session:
        application = AmbassadorApplication(
            user_id=callback.from_user.id,
            full_name=data['name'],
            age=data['age'],
            institution=data['institution'],
            city=data['city'],
            contact=data['contact'],
            role=data['role'],
            status='pending'
        )
        session.add(application)
        await session.flush()

        admin_text = (
            f"🆕 <b>Новая заявка посланника!</b>\n\n"
            f"<b>ID:</b> {application.id}\n"
            f"<b>От:</b> @{html.quote(callback.from_user.username or 'нет')}\n"
            f"<b>Имя:</b> {html.quote(data['name'])}\n"
            f"<b>Возраст:</b> {data['age']}\n"
            f"<b>Уч. заведение:</b> {html.quote(data['institution'])}\n"
            f"<b>Город:</b> {html.quote(data['city'])}\n"
            f"<b>Роль:</b> {html.quote(data['role_text'])}\n"
            f"<b>Контакт:</b> {html.quote(data['contact'])}\n\n"
            f"Статус: ⏳ Ожидает рассмотрения\n"
            f"Одобрить: <code>/approve {application.id}</code> | Отклонить: <code>/reject {application.id} [причина]</code>"
        )

        await bot.send_message(
            ADMIN_CHAT_ID,
            admin_text,
            parse_mode=ParseMode.HTML
        )

        await session.commit()

    await state.clear()
    await callback.message.edit_text(
        "✅ <b>Заявка отправлена!</b>\n\n"
        "Мы рассмотрим её в ближайшее время и свяжемся с вами.\n"
        "Спасибо за ваше желание изменить мир к лучшему! 🌍\n\n"
        "<b>Главное меню:</b>",
        reply_markup=get_main_kb(),
        parse_mode=ParseMode.HTML
    )
    await callback.answer()


@router.callback_query(F.data == "amb_restart")
async def restart_application(callback: CallbackQuery, state: FSMContext):
    """Перезапуск формы"""
    await state.clear()
    await callback.message.edit_text(
        "🔄 <b>Заполните анкету заново</b>\n\n"
        "<b>Шаг 1/6:</b> Введите ваши имя и фамилию:",
        reply_markup=get_amb_cancel_kb(),
        parse_mode=ParseMode.HTML
    )
    await state.set_state(AmbassadorForm.name)
    await callback.answer()


@router.callback_query(F.data == "amb_cancel")
async def cancel_application(callback: CallbackQuery, state: FSMContext):
    """Отмена заполнения на любом шаге с возвратом в меню"""
    await state.clear()
    try:
        await callback.message.edit_text(
            "❌ Заполнение анкеты отменено.\n\n<b>Главное меню:</b>",
            reply_markup=get_main_kb(),
            parse_mode=ParseMode.HTML
        )
    except Exception:
        await callback.message.answer(
            "❌ Заполнение анкеты отменено.\n\n<b>Главное меню:</b>",
            reply_markup=get_main_kb(),
            parse_mode=ParseMode.HTML
        )
    await callback.answer()
