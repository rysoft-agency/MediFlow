# Klinika boti + Mini App

Telegram bot klinika uchun. **Hamma narsa bot chatining ichida ishlaydi (tunnel yoki sayt kerak emas)**;
Mini App (MediFlow ko'rinishi) esa ixtiyoriy qulaylik uchun.

## Bot menyusi (rolga qarab)
- **Bemor** (raqamini yuborib ro'yxatdan o'tgan): ➕ Qabulga yozilish (mutaxassislik → shifokor → kun → vaqt → tasdiq),
  📋 Qabullarim (ko'chirish, bekor qilish), 👨‍⚕️ Shifokorlar. Eslatmalar avtomatik keladi.
- **Administrator** (`ADMIN_IDS`): ➕ Yangi qabul, 📅 Qabullar (kunlik ro'yxat, ko'chirish, bekor qilish, holat),
  👤 Bemorlar (qidirish, qo'shish), 🩺 Shifokorlar (jadval, ta'til, faollik), 📊 Hisobot, 📜 Tarix.
- **Shifokor** (Telegram ID shifokor kartasiga kiritilgan): 🗓 Bugungi qabullar, 👥 Bemorlarim.
- **Mehmon**: shifokorlar ro'yxati va telefon raqamini yuborib ro'yxatdan o'tish.
- Qabul yozilsa, ko'chirilsa yoki bekor qilinsa, tegishli tomonlarga (bemor, shifokor, administrator) xabar boradi.
- Buyruqlar: `/menu`, `/cancel`, `/id` (o'z Telegram ID ni bilish).

## Mini App (ixtiyoriy)
`WEBAPP_URL` (HTTPS) berilsa, botda "🏥 Ilovani ochish" tugmasi va menyu tugmasi paydo bo'ladi.
Bemor: shifokorlar (qidiruv, mutaxassislik), bo'sh vaqtlar, yozilish, ko'chirish, bekor qilish, profil.
Administrator: boshqaruv paneli (bugungi statistika, kechagi bilan farqi), bemorlar, shifokorlar, hisobot.

## 1. VS Code'da ishga tushirish
Python 3.11 yoki yangiroq kerak. Papkani VS Code'da oching (`File → Open Folder`),
keyin `Terminal → New Terminal`. Terminal **PowerShell** bo'lsin (qator `PS ...>` bilan boshlanadi).

Windows (PowerShell):
```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
```
Linux / macOS:
```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```
`Ctrl+Shift+P` → **Python: Select Interpreter** → `.venv` ni tanlang.

### `.env` faylini to'ldirish
Qiymatlar `=` dan keyin probelsiz va qo'shtirnoqsiz, **har biri alohida qatorda** yoziladi:
```
BOT_TOKEN=@BotFather bergan token
ADMIN_IDS=123456789
WEBAPP_URL=https://sizning-manzilingiz
DATABASE_URL=sqlite:///clinic.db
TIMEZONE=Asia/Tashkent
REMIND_HOURS=24
HOST=127.0.0.1
PORT=8000
RUN_BOT=1
```
- `BOT_TOKEN`: @BotFather → `/mybots` → botingiz → API Token.
- `ADMIN_IDS`: Telegram ID raqami (@userinfobot aytadi). Bir nechta bo'lsa vergul bilan: `111,222`.
- `WEBAPP_URL`: Mini App'ning **HTTPS** manzili (2-bo'limga qarang).
- Tokenni hech kimga ko'rsatmang va skrinshotga tushirmang. Chiqib ketgan bo'lsa,
  @BotFather → `/revoke` bilan almashtiring.
- `.env` faqat dastur ishga tushganda o'qiladi: o'zgartirgach botni qayta ishga tushiring.

Ishga tushirish: **F5** yoki (loyiha papkasida)
```powershell
.venv\Scripts\python -m app.main
```
Terminalda `Run polling for bot @...` va `Uvicorn running on http://127.0.0.1:8000` chiqsa, tayyor.
Baza avtomatik yaratiladi. Bir vaqtda faqat **bitta** nusxa ishlashi kerak.

## 2. Mini App'ni ko'rish

### Kompyuter brauzerida (tunnelsiz)
Server ishlab turganda ikkinchi terminalda:
```powershell
.venv\Scripts\python scripts\dev_link.py
```
Chiqqan havolani to'liq nusxalab brauzerda oching. Havola administrator sifatida kiritadi va
24 soat amal qiladi, uni hech kimga bermang. Boshqa rolni ko'rish uchun Telegram ID bering:
```powershell
.venv\Scripts\python scripts\dev_link.py 123456789
```
ID shifokorniki bo'lsa shifokor oynasi, ro'yxatga ulangan bemorniki bo'lsa bemor oynasi,
begona ID bo'lsa mehmon oynasi ochiladi.

### Telegram ichida
Telegram faqat HTTPS manzilni ochadi. Sinov uchun vaqtinchalik tunnel kerak.
Tunnel oynasi ochiq turishi shart, manzil har safar o'zgaradi:

| Usul | Buyruq |
|---|---|
| Cloudflare | `cloudflared tunnel --protocol http2 --url http://localhost:8000` |
| Pinggy (60 daqiqa) | `ssh -p 443 -R0:localhost:8000 a.pinggy.io` (parol so'ralsa Enter) |
| localhost.run | `ssh -o ServerAliveInterval=30 -R 80:localhost:8000 nokey@localhost.run` |

Tartib: avval botni ishga tushiring, tunnelni alohida terminalda oching, chiqqan
`https://...` manzilni `.env` dagi `WEBAPP_URL` ga yozing, botni qayta ishga tushiring,
Telegram'da `/start` bosing. Pinggy ogohlantirish sahifasi chiqsa, "Enter site" ni bosing.
Tarmoq tunnelni uzsa yoki manzil topilmasa, kompyuter DNS'ini `1.1.1.1` / `8.8.8.8` ga o'zgartiring.

Bepul tunnellar faqat sinash uchun. Doimiy ishlatish uchun 6-bo'limga qarang.

## 3. Rollar
| Kim | Nimani ko'radi |
|---|---|
| Administrator (`ADMIN_IDS`) | hamma bo'limlar: Bosh sahifa, Qabullar, Bemorlar, Shifokorlar, Hisobot, tarix |
| Shifokor (Telegram ID shifokor kartasiga yozilgan) | faqat o'z qabullari va bemorlari; qabulni "yakunlandi" / "kelmadi" deb belgilaydi |
| Bemor (raqamini botga yuborgan va klinikada ro'yxatda bor) | Bosh sahifa, Qabullarim (bekor qilish), Shifokorlar, o'zi qabulga yozilish |
| Boshqa foydalanuvchi (mehmon) | shifokorlar ro'yxati va raqam yuborish haqida ko'rsatma |

Bemor faqat o'z qabullariga tegadi. Bir bemor bir vaqtda 3 tagacha faol qabulga yoziladi.
Boshqa bemorlar, hisobot, tarix va shifokorning Telegram ID'si bemorga yopiq.

## 4. Foydalanish
1. Administrator **Shifokorlar** bo'limida shifokor qo'shadi: ish vaqti, kunlari, qabul davomiyligi.
   Shifokorning Telegram ID'si yozilsa, u ilovaga o'z jadvali bilan kiradi. Ta'til kunlari shu yerda.
2. **Bemorlar** bo'limida bemor qo'shiladi. Telefon raqami bemorning Telegram raqami bilan
   bir xil bo'lishi kerak, masalan `+998 90 123 45 67`.
3. **Qabullar** → "+ Qabulga yozish". Bir shifokorga bir vaqtga ikkita qabul yozilmaydi,
   ta'til va ish jadvalidan tashqari vaqtga yozib bo'lmaydi. Qabulni ko'chirish va bekor qilish mumkin.
4. Bemor botga `/start` bosadi, "📱 Raqamimni yuborish" tugmasini bosadi va ilovada qabullarini ko'radi.
   Qabulga `REMIND_HOURS` soat qolganda bot eslatma yuboradi (har qabulga bir marta;
   bot qayta ishga tushsa ham yo'qolmaydi).
5. **Hisobot**: holatlar, shifokorlar bo'yicha qabullar, yangi bemorlar, o'zgarishlar tarixi.

Tibbiy izoh faqat bemor roziligi belgilangandagina saqlanadi.

## 5. Testlar
```powershell
.venv\Scripts\python -m pytest
```
20 ta test: bir vaqtga ikki qabul, ta'til kuni, takroriy bemor, ko'chirish, bekor qilingan
vaqtning bo'shashi, ruxsatsiz kirish, eslatmaning ikki marta ketmasligi, bemor va mehmon huquqlari.

## 6. Serverga joylash
Doimiy ishlash uchun arzon VPS va HTTPS manzil kerak (tunnelsiz):
```
docker compose up -d --build
```
`.env` da `POSTGRES_PASSWORD` ni to'ldiring. `deploy/nginx.conf` ni domeningizga moslang va
certbot bilan HTTPS oling. `WEBAPP_URL` shu domen bo'ladi.
Zaxira nusxa: `python scripts/backup.py` (cron orqali har kuni). Docker'dagi baza uchun:
```
docker compose exec -T db pg_dump -U clinic -Fc clinic > backup.dump
```

## 7. Xatolar va yechimlari
| Xato | Sabab / yechim |
|---|---|
| `No module named 'app'` | Terminal loyiha papkasida emas. `cd` bilan papkaga kiring. |
| `Bot o'chirilgan (... BOT_TOKEN yo'q)` | `.env` yo'q, bo'sh yoki boshqa nomda (`.env.txt`). |
| `Web App URL ... is invalid` | `WEBAPP_URL` boshqa qator bilan qo'shilib ketgan yoki `https://` yo'q. |
| `TelegramConflictError` | Bot ikki joyda ishlayapti. Hammasini to'xtating: `Get-Process python \| Stop-Process -Force`. |
| `ERR_NAME_NOT_RESOLVED` / `Error 1033` / `No tunnel here` | Tunnel uzilgan yoki DNS ishlamayapti. Tunnelni qayta oching, yangi manzilni `.env` ga yozing, botni qayta ishga tushiring. |
| `Sizda ruxsat yo'q` | `ADMIN_IDS` da sizning Telegram ID'ingiz yo'q. |
| Bemor ilovada qabullarini ko'rmayapti | Bemorning raqami klinikada yo'q yoki boshqacha yozilgan; raqamini botga qaytadan yuborsin. |

## Tuzilishi
| Fayl | Vazifasi |
|---|---|
| `app/main.py` | hammasini ishga tushiradi |
| `app/bot.py` | Telegram bot (`/start`, raqam yuborish) |
| `app/api.py` | Mini App uchun API |
| `app/auth.py` | initData tekshiruvi va rollar |
| `app/services.py` | qabul, bemor, shifokor qoidalari |
| `app/models.py` | baza jadvallari |
| `app/reminders.py` | eslatmalar |
| `web/` | Mini App interfeysi |
| `migrations/` | Alembic |
| `scripts/` | `dev_link.py`, `backup.py` |
| `tests/` | testlar |

## Baza sxemasi
```
doctors 1──∞ vacations
doctors 1──∞ appointments ∞──1 patients
audit_log (mustaqil)
```

## Cheklovlar
- Eslatma uchun Redis/Celery o'rniga ilova ichidagi sikl ishlatilgan; holati bazada saqlanadi.
- Rate limit xotirada: bitta server jarayoni uchun.
- Tibbiy izoh bazada shifrlanmagan. Haqiqiy bemor ma'lumotlaridan oldin server va zaxira
  nusxalarga kirishni cheklang hamda mahalliy shaxsiy ma'lumotlar qonunchiligini tekshiring.
- Bepul tunnellar ishonchsiz: faqat sinash uchun.
- Bitta klinika uchun mo'ljallangan.