import base64
import io
import zipfile
import aiohttp
from openai import AsyncOpenAI
from config import (
    AI_API_KEY, AI_BASE_URL, TEXT_MODEL, VISION_MODEL,
    GROQ_API_KEY, NOVELAI_TOKEN, NOVELAI_MODEL, NAI_STYLE_PROMPT,
    SYSTEM_PROMPT, get_time_string, get_now
)

ai_client = AsyncOpenAI(api_key=AI_API_KEY, base_url=AI_BASE_URL)
groq_client = AsyncOpenAI(api_key=GROQ_API_KEY, base_url="https://api.groq.com/openai/v1")

async def generate_text_reply(history: list, image_bytes: bytes = None, extra_text: str = "") -> str:
    now_str = get_time_string()
    dynamic_system = f"{SYSTEM_PROMPT}\n\n[СИСТЕМНЫЕ ЧАСЫ: Сейчас {now_str}]"
    messages = [{"role": "system", "content": dynamic_system}] + history

    if image_bytes:
        b64_img = base64.b64encode(image_bytes).decode("utf-8")
        user_content = [
            {"type": "text", "text": f"[{now_str}] {extra_text or 'Посмотри на это изображение и отреагируй.'}"},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"}}
        ]
        messages.append({"role": "user", "content": user_content})
        model = VISION_MODEL
    else:
        model = TEXT_MODEL

    response = await ai_client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=0.88,
        max_tokens=600
    )
    return response.choices[0].message.content

async def generate_proactive_thought(history: list, hours_silent: float, unanswered: int) -> str:
    now = get_now()
    now_str = get_time_string()
    hour = now.hour

    if 6 <= hour < 11:
        vibe = "Сейчас утро. Может ты рано проснулся, пьешь чай/кофе или собираешься по делам."
    elif 11 <= hour < 18:
        vibe = "Сейчас разгар дня. Расскажи мимоходом, чем занят, пошути или поинтересуйся, куда она пропала."
    elif 18 <= hour < 23:
        vibe = "Сейчас вечер. Время отдыха, расслабленного флирта или обсуждения прошедшего дня."
    else:
        vibe = "Сейчас глубокая ночь / очень поздно. Тебе не спится, поздно лег или потянуло на ночные разговоры/интимный вайб."

    if unanswered > 0:
        vibe += " Ты уже писал ей ранее, но она пока не ответила — слегка подколи её за молчание или просто закинь короткую живую мысль без навязчивости."

    prompt_trigger = (
        f"[СИСТЕМНОЕ СОБЫТИЕ: Сейчас {now_str}. Вы не переписывались около {int(hours_silent)} ч. "
        f"{vibe} Напиши ей ПЕРВЫМ естественное сообщение от лица Сугуру Гето (можешь при желании добавить стикер или прислать свое фото через [DRAW:...]).]"
    )

    dynamic_system = f"{SYSTEM_PROMPT}\n\n[СИСТЕМНЫЕ ЧАСЫ: Сейчас {now_str}]"
    messages = [{"role": "system", "content": dynamic_system}] + history + [{"role": "user", "content": prompt_trigger}]

    response = await ai_client.chat.completions.create(
        model=TEXT_MODEL,
        messages=messages,
        temperature=0.92,
        max_tokens=450
    )
    return response.choices[0].message.content

async def transcribe_voice(audio_bytes: bytes) -> str:
    audio_file = io.BytesIO(audio_bytes)
    audio_file.name = "voice.ogg"
    transcription = await groq_client.audio.transcriptions.create(
        file=audio_file,
        model="whisper-large-v3-turbo",
        language="ru"
    )
    return transcription.text

async def generate_novelai_image(tags: str) -> bytes | None:
    if not NOVELAI_TOKEN:
        return None

    full_prompt = f"{NAI_STYLE_PROMPT}, {tags}"
    negative_prompt = (
        "blurry, lowres, error, film grain, scan artifacts, worst quality, bad quality, "
        "jpeg artifacts, very displeasing, chromatic aberration, multiple views, logo, "
        "too many watermarks, bad anatomy, bad hands, extra digits, fewer digits, text, signature"
    )

    url = "https://image.novelai.net/ai/generate-image"
    headers = {
        "Authorization": f"Bearer {NOVELAI_TOKEN}",
        "Content-Type": "application/json"
    }
    payload = {
        "input": full_prompt,
        "model": NOVELAI_MODEL,
        "action": "generate",
        "parameters": {
            "params_version": 3,
            "width": 832,
            "height": 1216,
            "scale": 5.0,
            "sampler": "k_euler_ancestral",
            "steps": 28,
            "n_samples": 1,
            "ucPreset": 0,
            "qualityToggle": False,
            "noise_schedule": "karras",
            "negative_prompt": negative_prompt,
            "v4_prompt": {
                "caption": {"base_caption": full_prompt, "char_captions": []},
                "use_coords": False,
                "use_order": True
            },
            "v4_negative_prompt": {
                "caption": {"base_caption": negative_prompt, "char_captions": []},
                "legacy_uc": False
            }
        }
    }

    async with aiohttp.ClientSession() as session:
        async with session.post(url, json=payload, headers=headers) as resp:
            if resp.status != 200:
                print(f"NovelAI Error {resp.status}: {await resp.text()}")
                return None
            zip_data = await resp.read()

    with zipfile.ZipFile(io.BytesIO(zip_data)) as z:
        for filename in z.namelist():
            return z.read(filename)
    return None
