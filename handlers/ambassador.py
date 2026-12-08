import re
from aiogram import Router, F, html
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.enums import ParseMode
from sqlalchemy import select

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
    "eco": "🌿 Эко-волонтёр",
}


def get_step_kb(keep_callback: str | None = None, keep_label: str | None = None):
    builder = InlineKeyboardBuilder()
    if keep_callback and keep_label:
        short_val = keep_label if len(keep_label) <= 28 else keep_label[:25] + "..."
        builder.row(
            InlineKeyboardButton(text=f"⏭ Оставить: {short_val}", callback_data=keep_callback)
        )
    builder.row(InlineKeyboardButton(text="❌ Отменить заполнение", callback_data="amb_cancel"))
    return builder.as_markup()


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
    if len(digits) in (10, 11) and re.fullmatch(r"[\+\d\s\-\(\)]{10,18}", clean):
        if len(digits) == 11 and digits[0] not in ("7", "8"):
            return False, "Номер из 11 цифр должен начинаться с +7 или 8 (например, <code>+79991234567</code>)."
        return True, clean
    return False, (
        "Введите корректный @username в Telegram (от 5 символов) или номер телефона "
        "из 10–11 цифр (например, <code>+79991234567</code>)."
    )
@router.callback_query(F.data == "menu_ambassador")
async def start_ambassador_form(callback: CallbackQuery, state: FSMContext):
    """Проверка текущего статуса посланника или старт новой анкеты"""
    await state.clear()

    async with AsyncSessionLocal() as session:
        pending_app = await session.scalar(
            select(AmbassadorApplication)
            .where(
                (AmbassadorApplication.user_id == callback.from_user.id)
                & (AmbassadorApplication.status == "pending")
            )
            .order_by(AmbassadorApplication.created_at.desc())
        )
        approved_app = await session.scalar(
            select(AmbassadorApplication)
            .where(
                (AmbassadorApplication.user_id == callback.from_user.id)
                & (AmbassadorApplication.status == "approved")
            )
            .order_by(AmbassadorApplication.created_at.desc())
        )

    if pending_app:
        builder = InlineKeyboardBuilder()
        builder.row(InlineKeyboardButton(text="◀️ В главное меню", callback_data="back_to_main_menu"))
        await callback.message.edit_text(
            f"⏳ <b>Ваша заявка (<code>#{pending_app.id}</code>) уже находится на рассмотрении!</b>\n\n"
            f"Дождитесь решения администраторов — уведомление придёт в этот чат.",
            reply_markup=builder.as_markup(),
            parse_mode=ParseMode.HTML,
        )
        await callback.answer()
        return

    if approved_app:
        role_display = ROLES.get(approved_app.role, approved_app.role)
        builder = InlineKeyboardBuilder()
        builder.row(
            InlineKeyboardButton(
                text="🔄 Изменить статус / данные посланника",
                callback_data="amb_edit_existing",
            )
        )
        builder.row(InlineKeyboardButton(text="◀️ В главное меню", callback_data="back_to_main_menu"))

        await callback.message.edit_text(
            f"🎓 <b>Вы уже являетесь посланником ЦУР!</b>\n\n"
            f"<b>Текущие данные профиля:</b>\n"
            f"• <b>Имя:</b> {html.quote(approved_app.full_name)}\n"
            f"• <b>Возраст:</b> {approved_app.age}\n"
            f"• <b>Уч. заведение:</b> {html.quote(approved_app.institution)}\n"
            f"• <b>Город:</b> {html.quote(approved_app.city)}\n"
            f"• <b>Роль:</b> {html.quote(str(role_display))}\n"
            f"• <b>Контакт:</b> <code>{html.quote(approved_app.contact)}</code>\n\n"
            f"Если хотите сменить роль или обновить данные, отправьте запрос на изменение:",
            reply_markup=builder.as_markup(),
            parse_mode=ParseMode.HTML,
        )
        await callback.answer()
        return

    await _begin_form(callback, state, existing=None)


@router.callback_query(F.data == "amb_edit_existing")
async def start_edit_existing_ambassador(callback: CallbackQuery, state: FSMContext):
    async with AsyncSessionLocal() as session:
        approved_app = await session.scalar(
            select(AmbassadorApplication)
            .where(
                (AmbassadorApplication.user_id == callback.from_user.id)
                & (AmbassadorApplication.status == "approved")
            )
            .order_by(AmbassadorApplication.created_at.desc())
        )

    if not approved_app:
        await _begin_form(callback, state, existing=None)
        return

    existing_data = {
        "name": approved_app.full_name,
        "age": approved_app.age,
        "institution": approved_app.institution,
        "city": approved_app.city,
        "role": approved_app.role,
        "role_text": ROLES.get(approved_app.role, approved_app.role),
        "contact": approved_app.contact,
    }
    await _begin_form(callback, state, existing=existing_data)


async def _begin_form(callback: CallbackQuery, state: FSMContext, existing: dict | None):
    await state.clear()
    is_update = existing is not None
    await state.update_data(is_update=is_update, existing=existing or {})

    keep_cb = "amb_keep_name" if is_update else None
    keep_lbl = existing["name"] if is_update else None

    header = "🔄 <b>Изменение статуса / данных посланника ЦУР</b>" if is_update else "🎓 <b>Стать посланником ЦУР</b>"
    hint = "\n<i>На каждом шаге можно оставить текущее значение кнопкой ниже.</i>" if is_update else ""

    text = (
        f"{header}\n\n"
        f"<b>Шаг 1/6:</b> Введите ваши имя и фамилию:{hint}"
    )
    await callback.message.edit_text(
        text,
        reply_markup=get_step_kb(keep_cb, keep_lbl),
        parse_mode=ParseMode.HTML,
    )
    await state.set_state(AmbassadorForm.name)
    await callback.answer()
# ---------- ШАГ 1: ИМЯ ----------
async def _go_to_age(target: Message | CallbackQuery, state: FSMContext, name_val: str):
    await state.update_data(name=name_val)
    data = await state.get_data()
    ex = data.get("existing", {})
    keep_cb = "amb_keep_age" if data.get("is_update") else None
    keep_lbl = str(ex.get("age")) if data.get("is_update") else None

    text = "<b>Шаг 2/6:</b> Введите ваш возраст (число от 7 до 100):"
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(text, reply_markup=get_step_kb(keep_cb, keep_lbl), parse_mode=ParseMode.HTML)
    else:
        await target.answer(text, reply_markup=get_step_kb(keep_cb, keep_lbl), parse_mode=ParseMode.HTML)
    await state.set_state(AmbassadorForm.age)


@router.callback_query(AmbassadorForm.name, F.data == "amb_keep_name")
async def keep_name(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await _go_to_age(callback, state, data["existing"]["name"])
    await callback.answer()


@router.message(AmbassadorForm.name)
async def process_name(message: Message, state: FSMContext):
    data = await state.get_data()
    ex = data.get("existing", {})
    kb = get_step_kb("amb_keep_name" if data.get("is_update") else None, ex.get("name"))

    if not message.text:
        await message.answer("❌ Пожалуйста, отправьте имя и фамилию текстом:", reply_markup=kb)
        return

    is_ok, res = _validate_full_name(message.text)
    if not is_ok:
        await message.answer(f"❌ {res}\nПопробуйте ещё раз:", reply_markup=kb)
        return

    await _go_to_age(message, state, res)


# ---------- ШАГ 2: ВОЗРАСТ ----------
async def _go_to_institution(target: Message | CallbackQuery, state: FSMContext, age_val: int):
    await state.update_data(age=age_val)
    data = await state.get_data()
    ex = data.get("existing", {})
    keep_cb = "amb_keep_institution" if data.get("is_update") else None
    keep_lbl = ex.get("institution") if data.get("is_update") else None

    text = "<b>Шаг 3/6:</b> Введите название вашей школы или вуза:"
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(text, reply_markup=get_step_kb(keep_cb, keep_lbl), parse_mode=ParseMode.HTML)
    else:
        await target.answer(text, reply_markup=get_step_kb(keep_cb, keep_lbl), parse_mode=ParseMode.HTML)
    await state.set_state(AmbassadorForm.institution)


@router.callback_query(AmbassadorForm.age, F.data == "amb_keep_age")
async def keep_age(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await _go_to_institution(callback, state, int(data["existing"]["age"]))
    await callback.answer()


@router.message(AmbassadorForm.age)
async def process_age(message: Message, state: FSMContext):
    data = await state.get_data()
    ex = data.get("existing", {})
    kb = get_step_kb("amb_keep_age" if data.get("is_update") else None, str(ex.get("age", "")))

    if not message.text:
        await message.answer("❌ Пожалуйста, введите возраст числом:", reply_markup=kb)
        return

    try:
        age = int(message.text.strip())
        if age < 7 or age > 100:
            await message.answer("❌ Возраст должен быть от 7 до 100 лет. Введите корректный возраст:", reply_markup=kb)
            return
    except ValueError:
        await message.answer("❌ Введите возраст целым числом (например, 16):", reply_markup=kb)
        return

    await _go_to_institution(message, state, age)


# ---------- ШАГ 3: УЧЕБНОЕ ЗАВЕДЕНИЕ ----------
async def _go_to_city(target: Message | CallbackQuery, state: FSMContext, inst_val: str):
    await state.update_data(institution=inst_val)
    data = await state.get_data()
    ex = data.get("existing", {})
    keep_cb = "amb_keep_city" if data.get("is_update") else None
    keep_lbl = ex.get("city") if data.get("is_update") else None

    text = "<b>Шаг 4/6:</b> Введите ваш город:"
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(text, reply_markup=get_step_kb(keep_cb, keep_lbl), parse_mode=ParseMode.HTML)
    else:
        await target.answer(text, reply_markup=get_step_kb(keep_cb, keep_lbl), parse_mode=ParseMode.HTML)
    await state.set_state(AmbassadorForm.city)


@router.callback_query(AmbassadorForm.institution, F.data == "amb_keep_institution")
async def keep_institution(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await _go_to_city(callback, state, data["existing"]["institution"])
    await callback.answer()


@router.message(AmbassadorForm.institution)
async def process_institution(message: Message, state: FSMContext):
    data = await state.get_data()
    ex = data.get("existing", {})
    kb = get_step_kb("amb_keep_institution" if data.get("is_update") else None, ex.get("institution"))

    if not message.text:
        await message.answer("❌ Пожалуйста, отправьте название текстом:", reply_markup=kb)
        return

    is_ok, res = _validate_text_field(message.text, "Учебное заведение", min_len=2, max_len=120)
    if not is_ok:
        await message.answer(f"❌ {res}\nПопробуйте ещё раз:", reply_markup=kb)
        return

    await _go_to_city(message, state, res)
# ---------- ШАГ 4: ГОРОД ----------
async def _go_to_role(target: Message | CallbackQuery, state: FSMContext, city_val: str):
    await state.update_data(city=city_val)
    data = await state.get_data()
    ex = data.get("existing", {})

    builder = InlineKeyboardBuilder()
    for role_id, role_text in ROLES.items():
        mark = " ✅" if data.get("is_update") and ex.get("role") == role_id else ""
        builder.row(InlineKeyboardButton(
            text=f"{role_text}{mark}",
            callback_data=f"amb_role_{role_id}"
        ))
    builder.row(InlineKeyboardButton(text="❌ Отменить заполнение", callback_data="amb_cancel"))

    text = "<b>Шаг 5/6:</b> Выберите вашу роль:"
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML)
    else:
        await target.answer(text, reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML)
    await state.set_state(AmbassadorForm.role)


@router.callback_query(AmbassadorForm.city, F.data == "amb_keep_city")
async def keep_city(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await _go_to_role(callback, state, data["existing"]["city"])
    await callback.answer()


@router.message(AmbassadorForm.city)
async def process_city(message: Message, state: FSMContext):
    data = await state.get_data()
    ex = data.get("existing", {})
    kb = get_step_kb("amb_keep_city" if data.get("is_update") else None, ex.get("city"))

    if not message.text:
        await message.answer("❌ Пожалуйста, отправьте название города текстом:", reply_markup=kb)
        return

    is_ok, res = _validate_text_field(message.text, "Город", min_len=2, max_len=60)
    if not is_ok:
        await message.answer(f"❌ {res}\nПопробуйте ещё раз:", reply_markup=kb)
        return

    await _go_to_role(message, state, res)


# ---------- ШАГ 5: РОЛЬ ----------
@router.callback_query(AmbassadorForm.role, F.data.startswith("amb_role_"))
async def process_role(callback: CallbackQuery, state: FSMContext):
    role = callback.data.replace("amb_role_", "")
    if role not in ROLES:
        await callback.answer("❌ Некорректная роль", show_alert=True)
        return

    role_text = ROLES[role]
    await state.update_data(role=role, role_text=role_text)
    data = await state.get_data()
    ex = data.get("existing", {})

    keep_cb = "amb_keep_contact" if data.get("is_update") else None
    keep_lbl = ex.get("contact") if data.get("is_update") else None

    await callback.message.edit_text(
        f"✅ Выбрана роль: <b>{role_text}</b>\n\n"
        f"<b>Шаг 6/6:</b> Введите ваш контакт (@username в Telegram или номер телефона из 10–11 цифр):",
        reply_markup=get_step_kb(keep_cb, keep_lbl),
        parse_mode=ParseMode.HTML,
    )
    await state.set_state(AmbassadorForm.contact)
    await callback.answer()


# ---------- ШАГ 6: КОНТАКТ ----------
async def _go_to_confirm(target: Message | CallbackQuery, state: FSMContext, contact_val: str):
    await state.update_data(contact=contact_val)
    data = await state.get_data()

    header = "📋 <b>Проверьте обновлённые данные:</b>" if data.get("is_update") else "📋 <b>Проверьте данные:</b>"
    text = (
        f"{header}\n\n"
        f"<b>Имя:</b> {html.quote(data['name'])}\n"
        f"<b>Возраст:</b> {data['age']}\n"
        f"<b>Уч. заведение:</b> {html.quote(data['institution'])}\n"
        f"<b>Город:</b> {html.quote(data['city'])}\n"
        f"<b>Роль:</b> {html.quote(data['role_text'])}\n"
        f"<b>Контакт:</b> <code>{html.quote(data['contact'])}</code>\n\n"
        f"Всё верно?"
    )

    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✅ Да, отправить", callback_data="amb_confirm"),
        InlineKeyboardButton(text="✏️ Заполнить заново", callback_data="amb_restart"),
    )
    builder.row(
        InlineKeyboardButton(text="❌ Отменить заполнение", callback_data="amb_cancel")
    )

    if isinstance(target, CallbackQuery):
        await target.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML)
    else:
        await target.answer(text, reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML)
    await state.set_state(AmbassadorForm.confirm)


@router.callback_query(AmbassadorForm.contact, F.data == "amb_keep_contact")
async def keep_contact(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await _go_to_confirm(callback, state, data["existing"]["contact"])
    await callback.answer()


@router.message(AmbassadorForm.contact)
async def process_contact(message: Message, state: FSMContext):
    data = await state.get_data()
    ex = data.get("existing", {})
    kb = get_step_kb("amb_keep_contact" if data.get("is_update") else None, ex.get("contact"))

    if not message.text:
        await message.answer("❌ Пожалуйста, отправьте контакт текстом:", reply_markup=kb, parse_mode=ParseMode.HTML)
        return

    is_ok, res = _validate_contact(message.text)
    if not is_ok:
        await message.answer(f"❌ {res}", reply_markup=kb, parse_mode=ParseMode.HTML)
        return

    await _go_to_confirm(message, state, res)


# ---------- ПОДТВЕРЖДЕНИЕ ----------
@router.callback_query(AmbassadorForm.confirm, F.data == "amb_confirm")
async def confirm_application(callback: CallbackQuery, state: FSMContext, bot):
    data = await state.get_data()
    if "name" not in data:
        await state.clear()
        await callback.message.edit_text("⚠️ Сессия анкеты устарела. Главное меню:", reply_markup=get_main_kb())
        await callback.answer()
        return

    is_update = data.get("is_update", False)

    async with AsyncSessionLocal() as session:
        application = AmbassadorApplication(
            user_id=callback.from_user.id,
            full_name=data["name"],
            age=data["age"],
            institution=data["institution"],
            city=data["city"],
            contact=data["contact"],
            role=data["role"],
            status="pending",
        )
        session.add(application)
        await session.flush()

        title = (
            "🔄 <b>Запрос на изменение статуса/данных посланника!</b>"
            if is_update
            else "🆕 <b>Новая заявка посланника!</b>"
        )

        admin_text = (
            f"{title}\n\n"
            f"<b>ID заявки:</b> <code>{application.id}</code>\n"
            f"<b>От:</b> @{html.quote(callback.from_user.username or 'нет')} (ID: <code>{callback.from_user.id}</code>)\n"
            f"<b>Имя:</b> {html.quote(data['name'])}\n"
            f"<b>Возраст:</b> {data['age']}\n"
            f"<b>Уч. заведение:</b> {html.quote(data['institution'])}\n"
            f"<b>Город:</b> {html.quote(data['city'])}\n"
            f"<b>Роль:</b> {html.quote(data['role_text'])}\n"
            f"<b>Контакт:</b> <code>{html.quote(data['contact'])}</code>\n\n"
            f"Статус: ⏳ Ожидает рассмотрения\n"
            f"Одобрить: <code>/approve {application.id}</code>\n"
            f"Отклонить: <code>/reject {application.id} [причина]</code>"
        )

        await bot.send_message(
            ADMIN_CHAT_ID,
            admin_text,
            parse_mode=ParseMode.HTML,
        )
        await session.commit()

    await state.clear()
    done_text = (
        "✅ <b>Запрос на изменение статуса/данных отправлен!</b>\n\n"
        "Администраторы рассмотрят изменения в ближайшее время.\n\n"
        "<b>Главное меню:</b>"
        if is_update
        else "✅ <b>Заявка отправлена!</b>\n\n"
        "Мы рассмотрим её в ближайшее время и свяжемся с вами.\n"
        "Спасибо за ваше желание изменить мир к лучшему! 🌍\n\n"
        "<b>Главное меню:</b>"
    )
    await callback.message.edit_text(
        done_text,
        reply_markup=get_main_kb(),
        parse_mode=ParseMode.HTML,
    )
    await callback.answer()


@router.callback_query(F.data == "amb_restart")
async def restart_application(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    existing = data.get("existing") if data.get("is_update") else None
    await _begin_form(callback, state, existing=existing)


@router.callback_query(F.data == "amb_cancel")
async def cancel_application(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        await callback.message.edit_text(
            "❌ Заполнение анкеты отменено.\n\n<b>Главное меню:</b>",
            reply_markup=get_main_kb(),
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        await callback.message.answer(
            "❌ Заполнение анкеты отменено.\n\n<b>Главное меню:</b>",
            reply_markup=get_main_kb(),
            parse_mode=ParseMode.HTML,
        )
    await callback.answer()
