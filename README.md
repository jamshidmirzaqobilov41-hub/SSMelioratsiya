# SSMelioratsiya

Sizot suvlari kuzatuv quduqlari haqida o'zbekcha javob beradigan Telegram bot. Yozma va ovozli savolni tushunadi.

- Tuman va quduq raqami bo'yicha suv sathini jadvaldan aytadi, shubhali qiymatlardan ogohlantiradi.
- Ovozli xabarga ovozda javob beradi. Nutqni tanish va o'qish shu kompyuterda bajariladi.
- Erkin savollarga AI (OpenRouter) javob beradi.
- Faqat ruxsat berilgan Telegram ID lar foydalana oladi.

## Ishga tushirish (Windows)

1. Python 3.11+, Node.js va FFmpeg o'rnating.
2. `.env.example` nusxasini `.env` deb nomlang, `BOT_TOKEN` (BotFather) va ixtiyoriy `OPENROUTER_TOKEN` ni yozing.
3. `ruxsat.txt` yarating, birinchi qatorga o'z ID raqamingizni yozing: `123456789 admin`.
4. `Sizot_suv_tahlil.xlsx` faylini shu papkaga qo'ying (tuzilishi quyida).
5. `ishga_tushirish.bat` ni ishga tushiring.

`.env`, `ruxsat.txt` va jadval omborga qo'shilmaydi.

## Jadval tuzilishi

- `Joriy oy` va `Oldingi oy`: 3-qatordan boshlab kadastr raqami, I, II, III dekada (m), oy, yil.
- `Sozlama`: `B3` eng katta ishonarli chuqurlik, `B4` dekadalar orasidagi shubhali farq, 16-qatordan tuman kodi va nomi.

## Fayllar

| Fayl | Vazifasi |
| --- | --- |
| `bot.py` | Telegram, jadval, ruxsatlar |
| `ai.py` | Erkin suhbat |
| `ovoz.py`, `ovoz/` | Nutqni tanish va o'qish, modellar |

## Litsenziyalar

Bot kodi MIT. `ovoz/stt` TinyASR (GPL-3.0, `ovoz/LICENSE-tinyasr.txt`). `ovoz/tts` Gapiring by Gapi (https://gapi.uz),
an adaptation of Kyutai Pocket TTS, CC BY 4.0 (`ovoz/tts/LICENSE`).
