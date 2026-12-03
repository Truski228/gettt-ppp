import asyncio
import random
import re
import time
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message, BufferedInputFile

from config import BOT_TOKEN, ALLOWED_USER_ID, MEDIA_LIBRARY, get_time_string
from database import (
    init_db, add_message, get_history, clear_history,
    register_user_activity, register_bot_proactive, get_users_to_ping
)
from ai_services import (
    generate_text_reply, generate_proactive_thought,
    transcribe_voice, generate_novelai_image
)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# ЖЕЛЕЗНЫЙ ФЕЙСКОНТРОЛЬ: бот реагирует ТОЛЬКО на твой Telegram ID!
# Всех остальных он будет просто молча игнорировать.
dp.message.filter(F.from_user.id == ALLOWED_USER_ID)

id_mode_users = set()

async def send_smart_reply(chat_id: int, raw_reply: str) -> str:
    """Отправляет чистый текст, стикеры и фото в ТГ, но сохраняет тег в память ИИ, чтобы он не забывал формат"""
    media_match = re.search(r"\[\s*MEDIA\s*:\s*(\w+)\s*\]", raw_reply, flags=re.IGNORECASE)
    draw_match = re.search(r"\[\s*DRAW\s*:\s*(.+?)\s*\]", raw_reply, flags=re.IGNORECASE | re.DOTALL)

    # Убираем технические и случайные ролевые скобки для отправки в чат пользователю
    clean_text = re.sub(r"\[\s*(?:MEDIA|DRAW)\s*:.*?\]", "", raw_reply, flags=re.IGNORECASE | re.DOTALL).strip()
    clean_text = re.sub(r"\[\s*(?:Отправляю|Фото|Селфи).*?\]", "", clean_text, flags=re.IGNORECASE).strip()

    if clean_text:
        await bot.send_message(chat_id, clean_text)

    if media_match:
        emotion = media_match.group(1).lower()
        items = MEDIA_LIBRARY.get(emotion, [])
        if items:
            file_id = random.choice(items)
            try:
                if file_id.startswith("CAAC"):
                    await bot.send_sticker(chat_id, file_id)
                else:
                    await bot.send_animation(chat_id, file_id)
            except Exception as e:
                print(f"Ошибка отправки медиа: {e}")

    memory_text = clean_text

    if draw_match:
        prompt_tags = draw_match.group(1).strip()
        # Сохраняем правильный тег в память ИИ, чтобы он стабильно кидал фото хоть 10 раз подряд
        memory_text = f"{clean_text} [DRAW: {prompt_tags}]".strip()
        await bot.send_chat_action(chat_id, "upload_photo")
        img_bytes = await generate_novelai_image(prompt_tags)
        if img_bytes:
            photo = BufferedInputFile(img_bytes, filename="geto_art.png")
            await bot.send_photo(chat_id, photo)
        else:
            await bot.send_message(chat_id, "Хм, камера подвела (ошибка NovelAI, проверь токен или модель).")

    return memory_text or "..."

async def proactive_life_loop():
    """Фоновый цикл: проверяет каждые 5 минут, не пора ли Гето написать самому"""
    while True:
        await asyncio.sleep(300)
        try:
            users = await get_users_to_ping()
            for uid, last_active, unanswered in users:
                if uid != ALLOWED_USER_ID:
                    continue
                hours_silent = max(1.0, (time.time() - last_active) / 3600)
                history = await get_history(uid)
                
                await bot.send_chat_action(uid, "typing")
                await asyncio.sleep(random.randint(3, 7))
                
                raw_reply = await generate_proactive_thought(history, hours_silent, unanswered)
                mem_reply = await send_smart_reply(uid, raw_reply)
                
                await add_message(uid, "assistant", mem_reply)
                await register_bot_proactive(uid)
        except Exception as e:
            print(f"Ошибка в цикле инициативы: {e}")

@dp.message(Command("start"))
async def cmd_start(message: Message):
    await register_user_activity(message.from_user.id)
    await message.answer("Привет. Рад, что ты написала. Рассказывай, как прошел твой день.\n\n(Команды: /reset — очистить память, /id — узнать ID стикера/гифки)")

@dp.message(Command("reset"))
async def cmd_reset(message: Message):
    await clear_history(message.from_user.id)
    await message.answer("Память очищена. Начнем с чистого листа.")

@dp.message(Command("id"))
async def cmd_id(message: Message):
    uid = message.from_user.id
    if uid in id_mode_users:
        id_mode_users.remove(uid)
        await message.answer("Режим получения ID выключен. Снова общаемся нормально.")
    else:
        id_mode_users.add(uid)
        await message.answer("Режим ID включен! Кидай стикеры или гифки, я выдам их коды для config.py. Чтобы выйти — снова жми /id.")

@dp.message(F.sticker | F.animation)
async def handle_stickers_and_gifs(message: Message):
    uid = message.from_user.id

    if uid in id_mode_users:
        if message.sticker:
            await message.answer(f"Стикер file_id:\n`{message.sticker.file_id}`", parse_mode="Markdown")
        elif message.animation:
            await message.answer(f"GIF file_id:\n`{message.animation.file_id}`", parse_mode="Markdown")
        return

    if message.sticker:
        await register_user_activity(uid)
        await bot.send_chat_action(message.chat.id, "typing")
        emoji = message.sticker.emoji or ""
        now_str = get_time_string()
        
        target_file_id = message.sticker.file_id if not (message.sticker.is_animated or message.sticker.is_video) else (message.sticker.thumbnail.file_id if message.sticker.thumbnail else None)
        
        history = await get_history(uid)
        if target_file_id:
            file = await bot.get_file(target_file_id)
            img_io = await bot.download_file(file.file_path)
            raw_reply = await generate_text_reply(history, image_bytes=img_io.read(), extra_text=f"Собеседница прислала стикер (эмодзи: {emoji}). Отреагируй!")
            await add_message(uid, "user", f"[{now_str}] [Стикер {emoji}]")
        else:
            await add_message(uid, "user", f"[{now_str}] [Прислала стикер {emoji}]")
            history = await get_history(uid)
            raw_reply = await generate_text_reply(history)

        mem_reply = await send_smart_reply(message.chat.id, raw_reply)
        await add_message(uid, "assistant", mem_reply)

@dp.message(F.voice)
async def handle_voice(message: Message):
    uid = message.from_user.id
    await register_user_activity(uid)
    await bot.send_chat_action(message.chat.id, "typing")
    
    file = await bot.get_file(message.voice.file_id)
    voice_io = await bot.download_file(file.file_path)
    text = await transcribe_voice(voice_io.read())
    now_str = get_time_string()
    
    await add_message(uid, "user", f"[{now_str}] [Голосовое сообщение]: {text}")
    history = await get_history(uid)
    raw_reply = await generate_text_reply(history)
    
    mem_reply = await send_smart_reply(message.chat.id, raw_reply)
    await add_message(uid, "assistant", mem_reply)

@dp.message(F.photo)
async def handle_photo(message: Message):
    uid = message.from_user.id
    await register_user_activity(uid)
    await bot.send_chat_action(message.chat.id, "typing")
    
    photo = message.photo[-1]
    file = await bot.get_file(photo.file_id)
    img_io = await bot.download_file(file.file_path)
    caption = message.caption or "Посмотри на это фото."
    now_str = get_time_string()
    
    history = await get_history(uid)
    raw_reply = await generate_text_reply(history, image_bytes=img_io.read(), extra_text=caption)
    
    await add_message(uid, "user", f"[{now_str}] [Прислала фото]: {caption}")
    mem_reply = await send_smart_reply(message.chat.id, raw_reply)
    await add_message(uid, "assistant", mem_reply)

@dp.message(F.text)
async def handle_text(message: Message):
    uid = message.from_user.id
    await register_user_activity(uid)
    await bot.send_chat_action(message.chat.id, "typing")
    
    now_str = get_time_string()
    await add_message(uid, "user", f"[{now_str}] {message.text}")
    history = await get_history(uid)
    raw_reply = await generate_text_reply(history)
    
    mem_reply = await send_smart_reply(message.chat.id, raw_reply)
    await add_message(uid, "assistant", mem_reply)

async def main():
    await init_db()
    asyncio.create_task(proactive_life_loop())
    print(f"Сугуру Гето вышел на связь (только для ID: {ALLOWED_USER_ID})...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
