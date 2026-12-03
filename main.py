import asyncio
import random
import re
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message, BufferedInputFile

from config import BOT_TOKEN, MEDIA_LIBRARY
from database import init_db, add_message, get_history, clear_history
from ai_services import generate_text_reply, transcribe_voice, generate_novelai_image

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# Режим "узнать ID стикера/гифки"
id_mode_users = set()

async def send_smart_reply(message: Message, raw_reply: str):
    """Вырезает спец-теги из ответа Гето и отправляет стикеры/гифки или генерирует арт"""
    media_match = re.search(r"\[MEDIA:(\w+)\]", raw_reply)
    draw_match = re.search(r"\[DRAW:\s*(.+?)\]", raw_reply)

    clean_text = re.sub(r"\[(MEDIA|DRAW):.*?\]", "", raw_reply).strip()

    if clean_text:
        await message.answer(clean_text)

    # Отправка стикера или GIF
    if media_match:
        emotion = media_match.group(1)
        items = MEDIA_LIBRARY.get(emotion, [])
        if items:
            file_id = random.choice(items)
            try:
                # В Telegram стикеры начинаются обычно с CAAC, а гифки с CgAC
                if file_id.startswith("CAAC"):
                    await message.answer_sticker(file_id)
                else:
                    await message.answer_animation(file_id)
            except Exception as e:
                print(f"Ошибка отправки медиа: {e}")

    # Генерация картинки в NovelAI
    if draw_match:
        prompt_tags = draw_match.group(1)
        await bot.send_chat_action(message.chat.id, "upload_photo")
        img_bytes = await generate_novelai_image(prompt_tags)
        if img_bytes:
            photo = BufferedInputFile(img_bytes, filename="geto_art.png")
            await message.answer_photo(photo)
        else:
            await message.answer("Хм, кисти подвели (ошибка NovelAI, проверь токен или Anlas).")

    return clean_text

@dp.message(Command("start"))
async def cmd_start(message: Message):
    await message.answer("Ну здравствуй. Решила заглянуть на огонек? Рассказывай, как твой день.\n\n(Команды: /reset — очистить память, /id — узнать ID стикера/гифки)")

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
        await message.answer("Режим ID включен! Кидай мне любые стикеры или гифки, я выдам их коды для config.py. Чтобы выйти — снова жми /id.")

# Перехват стикеров и гифок в режиме /id
@dp.message(F.sticker | F.animation)
async def handle_stickers_and_gifs(message: Message):
    uid = message.from_user.id

    if uid in id_mode_users:
        if message.sticker:
            await message.answer(f"Стикер file_id:\n`{message.sticker.file_id}`", parse_mode="Markdown")
        elif message.animation:
            await message.answer(f"GIF file_id:\n`{message.animation.file_id}`", parse_mode="Markdown")
        return

    # Если это обычный диалог и юзер скинул стикер — распознаем его!
    if message.sticker:
        await bot.send_chat_action(message.chat.id, "typing")
        emoji = message.sticker.emoji or ""
        
        # Для обычных стикеров берем сам файл, для видео/анимированных — превьюшку (thumbnail)!
        target_file_id = message.sticker.file_id if not (message.sticker.is_animated or message.sticker.is_video) else (message.sticker.thumbnail.file_id if message.sticker.thumbnail else None)
        
        history = await get_history(uid)
        if target_file_id:
            file = await bot.get_file(target_file_id)
            img_io = await bot.download_file(file.file_path)
            raw_reply = await generate_text_reply(history, image_bytes=img_io.read(), extra_text=f"Собеседница прислала стикер (эмодзи: {emoji}). Отреагируй!")
        else:
            await add_message(uid, "user", f"[Прислала стикер с эмодзи {emoji}]")
            history = await get_history(uid)
            raw_reply = await generate_text_reply(history)

        await add_message(uid, "user", f"[Стикер {emoji}]")
        clean = await send_smart_reply(message, raw_reply)
        await add_message(uid, "assistant", clean)

# Обработка ГОЛОСОВЫХ
@dp.message(F.voice)
async def handle_voice(message: Message):
    uid = message.from_user.id
    await bot.send_chat_action(message.chat.id, "typing")
    
    file = await bot.get_file(message.voice.file_id)
    voice_io = await bot.download_file(file.file_path)
    text = await transcribe_voice(voice_io.read())
    
    await add_message(uid, "user", f"[Голосовое сообщение]: {text}")
    history = await get_history(uid)
    raw_reply = await generate_text_reply(history)
    
    clean = await send_smart_reply(message, raw_reply)
    await add_message(uid, "assistant", clean)

# Обработка ФОТО
@dp.message(F.photo)
async def handle_photo(message: Message):
    uid = message.from_user.id
    await bot.send_chat_action(message.chat.id, "typing")
    
    photo = message.photo[-1] # Берем лучшее качество
    file = await bot.get_file(photo.file_id)
    img_io = await bot.download_file(file.file_path)
    caption = message.caption or "Посмотри на это фото."
    
    history = await get_history(uid)
    raw_reply = await generate_text_reply(history, image_bytes=img_io.read(), extra_text=caption)
    
    await add_message(uid, "user", f"[Прислала фото]: {caption}")
    clean = await send_smart_reply(message, raw_reply)
    await add_message(uid, "assistant", clean)

# Обработка ТЕКСТА
@dp.message(F.text)
async def handle_text(message: Message):
    uid = message.from_user.id
    await bot.send_chat_action(message.chat.id, "typing")
    
    await add_message(uid, "user", message.text)
    history = await get_history(uid)
    raw_reply = await generate_text_reply(history)
    
    clean = await send_smart_reply(message, raw_reply)
    await add_message(uid, "assistant", clean)

async def main():
    await init_db()
    print("Сугуру Гето вышел на связь...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
