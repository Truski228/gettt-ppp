import base64
import io
import zipfile
import aiohttp
from openai import AsyncOpenAI
from config import (
    AI_API_KEY, AI_BASE_URL, TEXT_MODEL, VISION_MODEL,
    GROQ_API_KEY, NOVELAI_TOKEN, SYSTEM_PROMPT
)

# Клиент для текста и зрения (Grok / OpenRouter)
ai_client = AsyncOpenAI(api_key=AI_API_KEY, base_url=AI_BASE_URL)

# Клиент для распознавания голоса (Groq)
groq_client = AsyncOpenAI(api_key=GROQ_API_KEY, base_url="https://api.groq.com/openai/v1")

async def generate_text_reply(history: list, image_bytes: bytes = None, extra_text: str = "") -> str:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history

    if image_bytes:
        b64_img = base64.b64encode(image_bytes).decode("utf-8")
        user_content = [
            {"type": "text", "text": extra_text or "Посмотри на это изображение/стикер и отреагируй в своем стиле."},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"}}
        ]
        messages.append({"role": "user", "content": user_content})
        model = VISION_MODEL
    else:
        model = TEXT_MODEL

    response = await ai_client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=0.85,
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

    url = "https://image.novelai.net/ai/generate-image"
    headers = {
        "Authorization": f"Bearer {NOVELAI_TOKEN}",
        "Content-Type": "application/json"
    }
    payload = {
        "input": f"{tags}, best quality, amazing quality, very aesthetic, absurdres",
        "model": "nai-diffusion-3",
        "action": "generate",
        "parameters": {
            "params_version": 1,
            "width": 832,
            "height": 1216,
            "scale": 5.0,
            "sampler": "k_euler",
            "steps": 28,
            "n_samples": 1,
            "ucPreset": 0,
            "qualityToggle": True,
            "negative_prompt": ", lowres, {bad}, error, fewer, extra, missing, worst quality, jpeg artifacts, bad quality, watermark, displeasing, chromatic aberration, signature, extra digits, artistic error, username, scan"
        }
    }
    # Примечание: если захочешь 18+ арты, просто убери "nsfw," из negative_prompt выше ;)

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
