import asyncio
from aiogram import Bot, Dispatcher, BaseMiddleware, F
from aiogram.types import Message, CallbackQuery, BotCommand
from aiogram.enums import ChatType
from config import BOT_TOKEN, ADMIN_CHAT_ID
from database import create_table

from handlers.main_menu import router as main_menu_router
from handlers.sdg import router as sdg_router
from handlers.start import router as start_router
from handlers.settings import router as settings_router
from handlers.questions import router as questions_router
from handlers.admin import router as admin_router
from handlers.quizzes import router as quiz_router
from handlers.games import games_router
from handlers.ambassador import router as ambassador_router
from handlers.feedback import router as feedback_router
from handlers.contest import router as contest_router
from handlers.admin_content import router as admin_content_router

# Фильтр ТОЛЬКО для личных сообщений (start_router, admin_router и contest_router работают и в админ-чате)
for r in (
    sdg_router,
    main_menu_router,
    settings_router,
    questions_router,
    quiz_router,
    games_router,
    ambassador_router,
    feedback_router,
):
    r.message.filter(F.chat.type == ChatType.PRIVATE)
    r.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)


class AdminChatBlocker(BaseMiddleware):
    async def __call__(self, handler, event, data):
        chat_id = None
        if isinstance(event, Message):
            chat_id = event.chat.id
        elif isinstance(event, CallbackQuery) and event.message:
            chat_id = event.message.chat.id

        if chat_id == ADMIN_CHAT_ID:
            # 1. Пропускаем ввод текста в админских FSM (контент ЦУР, рассылка, ответ на вопрос)
            state = data.get("state")
            if state:
                current_state = await state.get_state()
                if current_state and (
                    current_state.startswith("ContentForm")
                    or current_state.startswith("BroadcastState")
                    or current_state.startswith("ReplyQuestionState")
                ):
                    return await handler(event, data)

            # 2. Разрешаем команды
            if isinstance(event, Message) and event.text:
                if event.text.startswith("/"):
                    return await handler(event, data)
                return

            # 3. Разрешаем админские кнопки
            if isinstance(event, CallbackQuery) and event.data:
                allowed_callbacks = (
                    "contest_approve_",
                    "contest_reject_",
                    "jury_",
                    "admin_",
                    "reply_q_",
                    "toggle_",
                    "edit_sdg_",
                    "edit_age_",
                    "edit_text_",
                    "edit_video_",
                    "edit_clear_",
                )
                if any(event.data.startswith(prefix) for prefix in allowed_callbacks):
                    return await handler(event, data)

            return

        return await handler(event, data)


bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

dp.message.outer_middleware(AdminChatBlocker())
dp.callback_query.outer_middleware(AdminChatBlocker())


async def main():
    await create_table()
    print("✅ Таблицы созданы/проверены")

    await bot.set_my_commands([
        BotCommand(command="start", description="Главное меню"),
        BotCommand(command="help", description="Список команд и панель админа"),
    ])

    dp.include_router(sdg_router)
    dp.include_router(contest_router)
    dp.include_router(main_menu_router)
    dp.include_router(start_router)
    dp.include_router(settings_router)
    dp.include_router(questions_router)
    dp.include_router(admin_router)
    dp.include_router(quiz_router)
    dp.include_router(games_router)
    dp.include_router(ambassador_router)
    dp.include_router(feedback_router)
    dp.include_router(admin_content_router)

    print("🤖 Бот запущен!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
