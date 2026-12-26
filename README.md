# Multi-Account Telegram Userbot Factory

Render Web Service va UptimeRobot uchun moslashtirilgan, stiker va emojilarsiz, yuqori tezlikdagi ko'p akkauntli Telegram userbot boshqaruv tizimi.

## Imkoniyatlar
- **Ko'p akkaunt (Multi-Account):** Telefon raqam + kod (tugmalar yoki matn) + 2FA yoki `StringSession` orqali istalgancha akkaunt ulash. Barcha funksiyalar har bir akkauntda mustaqil ishlaydi.
- **Soat (Ism va Bio alohida):** 100+ ta Unicode va dunyo yozuvlari shriftlari (Bold, Sans Bold, Double-Struck, Monospace, Fullwidth, Digital LCD 7-segment, Superscript, Subscript, Doira, Qavsli, Arab, Fors, Hind, Tailand, Tibet, Myanma, Kmer, Mo'g'ul, Xitoy/Yapon/Koreys, Rim, Brayl, kombinatsiyali chiziqlar va barcha Unicode raqam skriptlari), 17 ta ajratgich, 22 ta ramka, 12/24 soat format, maxsus shablonlar (`{time}`, `{text}`, `{date}`, `{day}`, `{weekday}`), maxsus raqamlar va alohida vaqt mintaqasi.
- **Salomlashish:** Animatsiyali xabar tahrirlash zanjiri, o'zgaruvchilar (`{name}`, `{first_name}`, `{username}`, `{time}`, `{date}`), interval (`day`, `1h`, `6h`, `12h`, `once`, `always`), auditoriya filtri (`all`, `non_contacts`, `contacts`), cheklov ro'yxati (skip list).
- **AFK / Avto-javob:** Band vaqtingizda alohida avto-javob (takrorlanish oralig'i sozlanadi).
- **Kalit so'z javoblari:** Shaxsiy chatlarda kalit so'zga avtomatik javob (`contains` / `exact`).
- **Tahrir va O'chirish kuzatuv:** Shaxsiy va ixtiyoriy guruhlarda tahrirlangan va o'chirilgan xabarlarni (shu jumladan media turi bilan) egalariga xabar berish.
- **Bir martalik (TTL) media saqlash:** O'chib ketuvchi rasm va videolarni avtomatik saqlab yuborish.
- **Arxivlash va eksport:** WAL rejimli tezkor SQLite, qidiruv, TXT / CSV / JSON eksport.
- **Online nazorati:** `Online yashirish` yoki `Doim online` rejimlari.
- **Avto o'qish:** Shaxsiy xabarlarni avtomatik o'qilgan qilish.
- **Rejali xabarlar:** Bir martalik yoki takrorlanuvchi xabarlar yuborish.
- **Dot buyruqlar:** `.help`, `.ping`, `.id`, `.info`, `.clock`, `.fonts`, `.font`, `.biofont`, `.afk`, `.calc`, `.b64`, `.db64`, `.rev`, `.upper`, `.lower`, `.count`, `.stats`, `.save`, `.del`.
- **Backup / Restore:** SQLite (`.db`) va JSON (`.json`) zaxira nusxa va `/restore`.
- **Sozlamani nusxalash:** Bir akkaunt sozlamalarini boshqa akkauntga bir tugmada ko'chirish.

## Render Web Service sozlash
- **Runtime:** Python 3
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `python bot.py`
- **Health Check Path:** `/health`

## UptimeRobot sozlash
- Monitor turi: `HTTP(s)`
- URL: `https://<sizning-servis>.onrender.com/health` (yoki `/` )
- Interval: `5 minutes`
