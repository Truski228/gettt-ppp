import base64
import io
import zipfile
import aiohttp
from openai import AsyncOpenAI
from config import (
    AI_API_KEY, AI_BASE_URL, TEXT_MODEL, VISION_MODEL,
    GROQ_API_KEY, NOVELAI_TOKEN, NOVELAI_MODEL, NAI_STYLE_PROMPT, SYSTEM_PROMPT
)

ai_client = AsyncOpenAI(api_key=AI_API_KEY, base_url=AI_BASE_URL)
groq_client = AsyncOpenAI(api_key=GROQ_API_KEY, base_url="https://api.groq.com/openai/v1")

async def generate_text_reply(history: list, image_bytes: bytes = None, extra_text: str = "") -> str:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history

    if image_bytes:
        b64_img = base64.b64encode(image_bytes).decode("utf-8")
        user_content = [
            {"type": "text", "text": extra_text or "Посмотри на это изображение и отреагируй в своем стиле."},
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

    # Склеиваем твой авторский пресет и теги сцены от Гето
    full_prompt = f"{NAI_STYLE_PROMPT}, {tags}"
    
    # Негативный промпт БЕЗ запрета на 18+ (только защита от кривой анатомии и мыла)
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
    
    # Современный формат запроса NovelAI (с поддержкой весов :: и v4/v5 промптов)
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
            "qualityToggle": False, # Выключено, так как у тебя свои теги качества в стиле!
            "noise_schedule": "karras",
            "negative_prompt": negative_prompt,
            "v4_prompt": {
                "caption": {
                    "base_caption": full_prompt,
                    "char_captions": []
                },
                "use_coords": False,
                "use_order": True
            },
            "v4_negative_prompt": {
                "caption": {
                    "base_caption": negative_prompt,
                    "char_captions": []
                },
                "legacy_uc": False
            }
        }
    }

    async with aiohttp.ClientSession() as session:
        async with session.post(url, json=payload, headers=headers) as resp:
            if resp.status != 200:
                err_text = await resp.text()
                print(f"NovelAI Error {resp.status}: {err_text}")
                return None
            zip_data = await resp.read()

    with zipfile.ZipFile(io.BytesIO(zip_data)) as z:
        for filename in z.namelist():
            return z.read(filename)
    return None
