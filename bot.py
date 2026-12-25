"""Kuzatuv quduqlari haqida javob beradigan Telegram bot.

Ma'lumotni yonidagi Sizot_suv_tahlil.xlsx faylidan o'qiydi. Fayl saqlansa, o'zi yangilaydi.
.env yoki token.txt - BotFather bergan token
ruxsat.txt  - foydalana oladiganlar: har qatorda ID va ism, admin uchun "ID admin"
"""
import difflib
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import openpyxl

import ai
from ovoz import MAX_SONIYA, Ovoz, lotincha, metr_soz, oy_soz, son_soz, sonlarni_raqamga, tartib_soz

PAPKA = Path(__file__).resolve().parent
JADVAL = PAPKA / "Sizot_suv_tahlil.xlsx"
TOKEN_FAYL = PAPKA / "token.txt"
ENV_FAYL = PAPKA / ".env"
RUXSAT_FAYL = PAPKA / "ruxsat.txt"
MAX_OVOZ_BAYT = 2 * 1024 * 1024
QULF = threading.Lock()  # jadval va ruxsat faylini bir vaqtda bitta xabar o'zgartiradi
TARIX = {}  # {ID: oxirgi 10 ta savol-javob}, bot o'chsa tozalanadi
ODDIY_SOZLAR = set("""tuman tumani tumanida tumanidagi viloyat viloyati viloyatida quduq quduqni quduqda quduqning
    raqamli kuzatuv haqida boyicha malumot malumotlar malumotni ber bering menga ayt ayting korsat suv suvi sathi satxi
    sathini sizot qancha nechchi necha qanday iltimos kerak salom assalomu alaykum""".split())

YORDAM = (
    "Quduq haqida yozing yoki 🎤 ovozli xabar yuboring. Masalan:\n\n"
    "• Yuqori Chirchiq tumani 8 quduq\n"
    "• Юқори Чирчиқ 8\n"
    "• Bekobod (tuman bo'yicha xulosa)\n"
    "• 02-6-27-11-5-239-13-8 (kadastr raqami)\n\n"
    "Erkin savol ham bersangiz bo'ladi:\n"
    "• Qaysi tumanda suv eng yuza?\n"
    "• Sho'rlanishning oldini qanday olish mumkin?\n\n"
    "/yangi - yangi suhbat boshlash"
)


def soddalashtir(matn):
    """Kirill va lotin yozuvini, tutuq belgilarini bir xil ko'rinishga keltiradi."""
    return re.sub(r"[^a-z0-9]", "", lotincha(matn).lower()).replace("x", "h")


def olchov(qiymat):
    """Katakdagi o'lchovni songa aylantiradi. "4,23" kabi matnni ham tushunadi."""
    if isinstance(qiymat, str):
        try:
            qiymat = float(qiymat.strip().replace(",", "."))
        except ValueError:
            return None
    return qiymat if isinstance(qiymat, (int, float)) and qiymat > 0 else None


def son(qiymat):
    return f"{qiymat:.2f}".replace(".", ",")


class Baza:
    def __init__(self, yol):
        self.yol = yol
        self.vaqt = None
        self.yangila()

    def yangila(self):
        vaqt = self.yol.stat().st_mtime
        if vaqt == self.vaqt:
            return
        wb = openpyxl.load_workbook(self.yol, data_only=True, read_only=True)
        try:
            sozlama = list(wb["Sozlama"].iter_rows(max_col=2, values_only=True))
            limit, farq = float(sozlama[2][1]), float(sozlama[3][1])
            tumanlar = {str(a).strip(): str(b).strip() for a, b in sozlama[15:] if a and b}
            joriy, joriy_oy = self._oy(wb["Joriy oy"])
            oldingi, oldingi_oy = self._oy(wb["Oldingi oy"])
        finally:
            wb.close()
        self.limit, self.farq, self.tumanlar = limit, farq, tumanlar
        self.joriy, self.joriy_oy = joriy, joriy_oy
        self.oldingi, self.oldingi_oy = oldingi, oldingi_oy
        self.kalitlar = {k: soddalashtir(n.replace("tumani", "")) for k, n in tumanlar.items()}

        self.nom_bolaklari = {soddalashtir(b) for n in tumanlar.values() for b in n.split()}

        nisbat = Counter()
        for kadastr in joriy:
            a, b = self.ortacha(oldingi.get(kadastr)), self.ortacha(joriy[kadastr])
            if a and b:
                nisbat[round(b / a, 3)] += 1
        self.nusxa = None
        if nisbat:
            qiymat, soni = nisbat.most_common(1)[0]
            if soni / sum(nisbat.values()) > 0.3:
                self.nusxa = qiymat
        self.vaqt = vaqt

    @staticmethod
    def _oy(varaq):
        quduqlar, oy = {}, ""
        for q in varaq.iter_rows(min_row=3, max_col=6, values_only=True):
            if not q or not q[0]:
                continue
            quduqlar[str(q[0]).strip()] = [olchov(v) for v in q[1:4]]
            if not oy and q[4] and q[5]:
                oy = f"{int(q[4]):02d}.{int(q[5])}"
        return quduqlar, oy

    def ortacha(self, qiymatlar):
        togri = [v for v in qiymatlar or [] if v and v <= self.limit]
        return sum(togri) / len(togri) if togri else None

    def tuman_top(self, matn):
        matn = re.sub(r"toshkent\s*(?:viloyat|vil\b|shah)[\w']*", " ", lotincha(matn).lower())  # tuman emas, viloyat yoki shahar
        sozlar = [soddalashtir(x) for x in matn.split()]
        s = re.sub(r"\d", "", "".join(sozlar))
        # "Toshkent" viloyat nomi ham bo'lgani uchun oxirida tekshiriladi
        tartib = sorted(self.kalitlar.items(), key=lambda x: (x[1] == "toshkent", -len(x[1])))
        for kod, kalit in tartib:
            # "boka" kabi qisqa nom boshqa so'zlar orasidan chiqib qolmasin
            if kalit in s if len(kalit) >= 6 else any(x.startswith(kalit) for x in sozlar):
                return kod
        eng = (0, None)
        for kod, kalit in tartib:
            if len(kalit) < 6:
                continue
            for uzunlik in (len(kalit) - 1, len(kalit), len(kalit) + 1):
                for i in range(max(1, len(s) - uzunlik + 1)):
                    oxshash = difflib.SequenceMatcher(None, kalit, s[i:i + uzunlik]).ratio()
                    eng = max(eng, (oxshash, kod), key=lambda x: x[0])
        return eng[1] if eng[0] >= 0.85 else None

    def tuman_quduqlari(self, kod):
        return [k for k in self.joriy if k.split("-")[5:6] == [kod]]

    def javob(self, matn):
        """Savolga (matnli javob, ovozda aytiladigan javob) qaytaradi."""
        kadastr = re.search(r"\d+(?:-\d+){7}", matn)
        if kadastr:
            k = kadastr.group()
            if k in self.joriy:
                return self.quduq(k), self.quduq_ovoz(k)
            return f"{k} raqamli quduq jadvalda yo'q.", "Bunday raqamli quduq jadvalda yo'q."
        matn = sonlarni_raqamga(matn)
        kod = self.tuman_top(matn)
        raqamlar = re.findall(r"\d+", matn)
        if not kod:
            nomlar = ", ".join(self.tumanlar.values())
            return (f"Tuman nomini tushunmadim.\n\nTumanlar: {nomlar}\n\n{YORDAM}",
                    "Tuman nomini tushunmadim. Tuman nomi va quduq raqamini qaytadan ayting.")
        nom = self.tumanlar[kod]
        if not raqamlar:
            return self.tuman(kod), self.tuman_ovoz(kod)
        raqamlar = list(dict.fromkeys(int(r) for r in raqamlar if not re.fullmatch(r"20\d\d", r)))  # 2025 - yil
        if not raqamlar:
            return self.tuman(kod), self.tuman_ovoz(kod)
        if len(raqamlar) > 3:
            return ("Bir savolda ko'pi bilan 3 ta quduq raqamini yozing, masalan: Yuqori Chirchiq 8",
                    "Raqamlar juda ko'p. Ko'pi bilan uchta quduq raqamini ayting.")
        matnli, ovozli = [], []
        bor = {int(k.split("-")[-1]): k for k in self.tuman_quduqlari(kod)}
        for raqam in raqamlar:
            if raqam in bor:
                matnli.append(self.quduq(bor[raqam]))
                ovozli.append(self.quduq_ovoz(bor[raqam]))
            else:
                oraliq = f" Raqamlar {min(bor)} dan {max(bor)} gacha." if bor else ""
                matnli.append(f"{nom}: {raqam}-quduq jadvalda yo'q.{oraliq}")
                ovozli.append(f"{self.tuman_nomi(kod)}da bunday raqamli quduq jadvalda yo'q.")
        return "\n\n".join(matnli), " ".join(ovozli)

    def tuman_nomi(self, kod):
        nom = self.tumanlar.get(kod, "Noma'lum")
        return nom if nom.endswith("tumani") else f"{nom} tumani"

    def quduq_ovoz(self, k):
        kod, raqam = k.split("-")[5], int(k.split("-")[-1])
        d = self.joriy[k]
        q = [f"{self.tuman_nomi(kod)}, {tartib_soz(raqam)} quduq."]
        yangi, eski = self.ortacha(d), self.ortacha(self.oldingi.get(k))
        oy = oy_soz(self.joriy_oy)
        if not yangi:
            q.append(f"{oy.capitalize()} oyida o'lchov yo'q.")
            return " ".join(q)
        q.append(f"{oy.capitalize()} oyida suv sathi yer yuzasidan o'rtacha {metr_soz(yangi)} chuqurlikda.")
        if eski:
            q.append(f"Oldingi oyda {metr_soz(eski)} edi.")
        if max(v for v in d if v) > self.limit:
            q.append("Diqqat, bitta dekadadagi qiymat juda katta, xato bo'lishi mumkin.")
        if self.nusxami(yangi, eski):
            q.append("Diqqat, bu oyning raqami oldingi oydan hisoblab chiqarilganga o'xshaydi. Asl o'lchovni tekshiring.")
        return " ".join(q)

    def tuman_ovoz(self, kod):
        ids = self.tuman_quduqlari(kod)
        ort = [x for x in (self.ortacha(self.joriy[k]) for k in ids) if x]
        q = [f"{self.tuman_nomi(kod)}da {son_soz(len(ids))} ta kuzatuv qudug'i bor."]
        if ort:
            q.append(f"{oy_soz(self.joriy_oy).capitalize()} oyida o'rtacha chuqurlik {metr_soz(sum(ort) / len(ort))}.")
            q.append(f"{son_soz(sum(1 for x in ort if x < 2)).capitalize()} ta quduqda suv ikki metrdan yaqin.")
        return " ".join(q)

    def ai_malumot(self, matn):
        """AI uchun jadvaldan qisqa ma'lumot: hamma tuman, eng yuza quduqlar va savolda aytilgan joy."""
        q = [f"Joriy oy {self.joriy_oy}, oldingi oy {self.oldingi_oy}. Jami {len(self.joriy)} quduq. "
             "Mineralizatsiya va dayver ma'lumoti jadvalda yo'q."]
        if self.nusxa:
            q.append(f"OGOHLANTIRISH: joriy oy qiymatlari ko'p quduqda oldingi oyning aynan {self.nusxa} qismi, "
                     "ya'ni o'lchanmagan, hisoblab chiqarilgan bo'lishi mumkin. Oylik o'zgarishga tayanib bo'lmaydi.")
        q.append("Tuman | quduqlar | o'lchovi to'liq emas | joriy o'rtacha chuqurlik, m | oldingi, m | suv 2 m dan yaqin quduqlar")
        for kod, nom in self.tumanlar.items():
            ids = self.tuman_quduqlari(kod)
            j = [x for x in (self.ortacha(self.joriy[k]) for k in ids) if x]
            e = [x for x in (self.ortacha(self.oldingi.get(k)) for k in ids) if x]
            yoq = sum(1 for k in ids if sum(1 for v in self.joriy[k] if v) < 3)
            q.append(f"{nom} | {len(ids)} | {yoq} | {son(sum(j) / len(j)) if j else '-'} | "
                     f"{son(sum(e) / len(e)) if e else '-'} | {sum(1 for x in j if x < 2)}")
        for oy, oylik in ((self.joriy_oy, self.joriy), (self.oldingi_oy, self.oldingi)):
            hammasi = [x for x in map(self.ortacha, oylik.values()) if x]
            if hammasi:
                q.append(f"Viloyat bo'yicha {oy}: o'rtacha chuqurlik {son(sum(hammasi) / len(hammasi))} m, "
                         f"{len(hammasi)} quduqda o'lchov bor, {len(oylik) - len(hammasi)} quduqda umuman yo'q.")
        kod = self.tuman_top(matn)
        ort = sorted((x, k) for k in (self.tuman_quduqlari(kod) if kod else self.joriy) if (x := self.ortacha(self.joriy[k])))
        joy = self.tumanlar[kod] if kod else "Viloyat"

        def qator(juftlar):
            return "; ".join(f"{self.tumanlar.get(k.split('-')[5], '?')} {k.split('-')[-1]}-quduq {son(x)} m" for x, k in juftlar)
        q.append(f"{joy} bo'yicha suvi eng yuza quduqlar: {qator(ort[:10])}")
        q.append(f"{joy} bo'yicha suvi eng chuqur quduqlar: {qator(ort[:-6:-1])}")
        raqamlar = re.findall(r"\d+", sonlarni_raqamga(matn))
        for k in self.tuman_quduqlari(kod) if kod else ():
            if k.split("-")[-1] in raqamlar[:3]:
                q.append(self.quduq(k))
        return "\n".join(q)

    def nusxami(self, yangi, eski):
        return bool(yangi and eski and self.nusxa and round(yangi / eski, 3) == self.nusxa)

    def quduq(self, k):
        kod, raqam = k.split("-")[5], k.split("-")[-1]
        d = self.joriy[k]
        q = [f"📍 {self.tumanlar.get(kod, kod)}, {raqam}-quduq", f"Kadastr: {k}", "",
             f"Suv sathi, {self.joriy_oy} (yer yuzasidan, m):"]
        for nom, v in zip(("I", "II", "III"), d):
            q.append(f"  {nom} dekada: {son(v) if v else 'oʻlchov yoʻq'}")
        yangi, eski = self.ortacha(d), self.ortacha(self.oldingi.get(k))
        if yangi:
            q.append(f"  O'rtacha: {son(yangi)}")
        if eski:
            q.append(f"\nOldingi oy ({self.oldingi_oy}) o'rtachasi: {son(eski)}")
        if yangi and eski:
            o = yangi - eski
            holat = "o'zgarmagan" if abs(o) < 0.005 else f"{son(abs(o))} m " + ("ko'tarilgan" if o < 0 else "pasaygan")
            q.append(f"Suv sathi: {holat}")
        bor = [v for v in d if v]
        ogoh = []
        if len(bor) < 3:
            ogoh.append("o'lchov to'liq emas")
        if bor and max(bor) > self.limit:
            ogoh.append("qiymat juda katta, xato bo'lishi mumkin")
        elif bor and max(bor) - min(bor) > self.farq:
            ogoh.append(f"dekadalar farqi {son(self.farq)} m dan katta")
        elif len(bor) == 3 and max(bor) == min(bor):
            ogoh.append("uchala dekada bir xil")
        if self.nusxami(yangi, eski):
            ogoh.append(f"{self.joriy_oy} qiymati oldingi oyning aynan {str(self.nusxa).replace('.', ',')} qismi, "
                        "ko'p quduqda shunday. O'zgarishga tayanmang, asl o'lchovni tekshiring")
        if ogoh:
            q.append("\n⚠️ Diqqat:\n" + "\n".join(f"• {x}" for x in ogoh))
        q.append("\nMineralizatsiya: jadvalda hali yo'q")
        return "\n".join(q)

    def tuman(self, kod):
        ids = self.tuman_quduqlari(kod)
        ort = [x for x in (self.ortacha(self.joriy[k]) for k in ids) if x]
        yoq = sum(1 for k in ids if sum(1 for v in self.joriy[k] if v) < 3)
        q = [f"📊 {self.tumanlar[kod]}, {self.joriy_oy}", f"Jami quduq: {len(ids)}", f"O'lchovi to'liq emas: {yoq}"]
        if ort:
            q.append(f"O'rtacha chuqurlik: {son(sum(ort) / len(ort))} m")
            q.append(f"Suv 2 m dan yaqin: {sum(1 for x in ort if x < 2)} ta quduq")
        q.append(f"\nBitta quduq uchun raqamini ham yozing: {self.tumanlar[kod]} 8")
        return "\n".join(q)


ADMIN_YORDAM = (
    "\n\nAdmin buyruqlari:\n"
    "/royxat - ruxsati borlar\n"
    "/qosh 123456789 Ali - ruxsat berish\n"
    "/ochir 123456789 - ruxsatni olib tashlash"
)


def ruxsatlar():
    """Ruxsati borlar: {ID: ism}. Adminda ism o'rnida "admin" turadi."""
    if not RUXSAT_FAYL.exists():
        return {}
    qatorlar = RUXSAT_FAYL.read_text(encoding="utf-8-sig").splitlines()
    return {int(m[1]): m[2].strip() for m in (re.match(r"\s*(\d+)(.*)", x) for x in qatorlar) if m}


def ruxsat_saqla(royxat):
    yangi = RUXSAT_FAYL.with_suffix(".yangi")  # yozish chala qolsa ham eski ro'yxat saqlanadi
    yangi.write_text("".join(f"{k} {v}".strip() + "\n" for k, v in royxat.items()), encoding="utf-8")
    yangi.replace(RUXSAT_FAYL)


def admin_buyrugi(matn):
    """Admin buyrug'ini bajaradi. Bunday buyruq bo'lmasa, None qaytaradi."""
    royxat = ruxsatlar()
    qism = matn.split(maxsplit=2)
    buyruq = qism[0].split("@")[0].lower()
    if buyruq == "/royxat":
        return "Ruxsati borlar:\n" + "\n".join(f"{k} {v}" for k, v in royxat.items())
    if buyruq not in ("/qosh", "/ochir"):
        return None
    if len(qism) < 2 or not re.fullmatch(r"[0-9]{5,15}", qism[1]):
        return "ID raqamini ham yozing. Masalan: /qosh 123456789 Ali"
    kim = int(qism[1])
    if royxat.get(kim) == "admin":
        return "Bu adminning raqami, uni o'zgartirib bo'lmaydi."
    if buyruq == "/qosh":
        ism = " ".join(qism[2].split()) if len(qism) > 2 else ""
        royxat[kim] = "" if ism == "admin" else ism
        ruxsat_saqla(royxat)
        return f"✅ Ruxsat berildi: {kim} {royxat[kim]}".strip()
    if kim not in royxat:
        return "Bu raqam ro'yxatda yo'q."
    del royxat[kim]
    ruxsat_saqla(royxat)
    return f"Ruxsat olib tashlandi: {kim}"


def ai_savolmi(baza, matn):
    """Jadvaldan tayyor javob yetadimi (False) yoki savolni AI ga berish kerakmi (True)."""
    if re.search(r"\d+(?:-\d+){7}", matn):
        return False
    if not baza.tuman_top(matn):
        return True
    ortiqcha = 0
    for soz in re.sub(r"\d+", " ", sonlarni_raqamga(matn)).split():
        s = soddalashtir(soz)
        if len(s) > 2 and s not in ODDIY_SOZLAR and not s.startswith(("quduq", "tuman")) and not any(
                difflib.SequenceMatcher(None, s, b).ratio() >= 0.8 for b in baza.nom_bolaklari):
            ortiqcha += 2 if len(s) >= 6 else 1  # "mineralizatsiya" kabi uzun so'z bitta bo'lsa ham savol mavzusi
    return ortiqcha >= 2


def xabarga_javob(baza, xabar, ovozdan=None):
    """Xabarga (matnli javob, ovozda aytiladigan javob) qaytaradi. ovozdan - ovozli xabardan tanilgan matn."""
    kim = xabar.get("from", {}).get("id")
    with QULF:
        royxat = ruxsatlar()
        if kim not in royxat:
            return (f"Sizga hali ruxsat berilmagan.\nTelegram ID raqamingiz: {kim}\n"
                    "Shu raqamni bot adminiga yuboring."), None
        if ovozdan is not None:
            matn = ovozdan
        else:
            admin = royxat[kim] == "admin"
            matn = (xabar.get("text") or "").strip()[:1000]
            if matn.split("@")[0].lower() == "/yangi":
                TARIX.pop(kim, None)
                return "Yangi suhbat boshlandi. Savolingizni bering.", None
            if admin and matn.startswith("/"):
                natija = admin_buyrugi(matn)
                if natija:
                    return natija, None
            if not matn or matn.startswith("/"):
                return YORDAM + (ADMIN_YORDAM if admin else ""), None
        try:
            baza.yangila()
        except Exception as xato:  # fayl band yoki chala saqlangan: eski ma'lumot bilan davom etadi
            print("Jadval yangilanmadi:", type(xato).__name__)
        tarix = list(TARIX.get(kim, ()))
        tayyor = baza.javob(matn)
        erkin = ai_savolmi(baza, matn)
        malumot = baza.ai_malumot(matn) if erkin else None
    if erkin:  # AI sekin javob beradi, shuning uchun qulfdan tashqarida
        try:
            javob = ai.sora(matn, malumot, tarix)
            tayyor = javob, javob
        except ai.AiXato as xato:
            if baza.tuman_top(matn):
                tayyor = f"{tayyor[0]}\n\n({xato})", tayyor[1]
            else:
                return f"{xato}\n\nQuduq haqida esa so'rayverishingiz mumkin, masalan: Yuqori Chirchiq 8", str(xato)
    with QULF:
        TARIX.setdefault(kim, deque(maxlen=10)).append((matn, tayyor[0]))
    return tayyor


@contextmanager
def holat(token, chat, amal):
    """Uzoq ish tugaguncha Telegramda "yozmoqda" yoki "ovoz yozmoqda" belgisini ko'rsatib turadi."""
    tugadi = threading.Event()

    def korsat():
        while True:
            try:
                api(token, "sendChatAction", chat_id=chat, action=amal)
            except Exception:
                pass  # belgi chiqmasa ham javob berilaveradi
            if tugadi.wait(4):
                return

    threading.Thread(target=korsat, daemon=True).start()
    try:
        yield
    finally:
        tugadi.set()


def xabarni_bajar(token, baza, ovoz, xabar):
    """Bitta xabarga boshidan oxirigacha javob beradi."""
    chat = xabar["chat"]["id"]

    def yoz(matn):
        api(token, "sendMessage", chat_id=chat, text=matn[:4000])

    try:
        nutq = xabar.get("voice")
        with QULF:
            ruxsat_bor = xabar.get("from", {}).get("id") in ruxsatlar()
        if not nutq or not ruxsat_bor:
            with holat(token, chat, "typing"):
                javob = xabarga_javob(baza, xabar)[0]
            yoz(javob)
            return
        kamchilik = ovoz.kamchilik()
        if kamchilik:
            print("Ovoz ishlamaydi:", kamchilik)
            yoz("Ovozli xabar hozir ishlamaydi. Savolni yozib yuboring.")
            return
        if nutq.get("duration", 0) > MAX_SONIYA or nutq.get("file_size", 0) > MAX_OVOZ_BAYT:
            yoz(f"Ovozli xabar {MAX_SONIYA} soniyadan oshmasin.")
            return
        with holat(token, chat, "typing"):
            matn = ovoz.tani(faylni_ol(token, nutq["file_id"])).strip()
        if not matn:
            yoz("Ovozni eshitmadim. Mikrofonga yaqinroq gapirib, qayta yuboring.")
            return
        with holat(token, chat, "typing"):
            javob, aytiladi = xabarga_javob(baza, xabar, ovozdan=matn[:500])
        yoz(f"🎤 Eshitdim: {matn[:500]}\n\n{javob}")
        if aytiladi:
            try:
                with holat(token, chat, "record_voice"):
                    ovoz_yubor(token, chat, ovoz.gapir(aytiladi))
            except Exception as xato:
                print("Ovozli javob chiqmadi:", type(xato).__name__)
                yoz("Ovozli javob tayyorlanmadi, javob matni yuqorida.")
    except Exception as xato:  # bitta xabardagi xato botni to'xtatmasin
        print("Xabarga javob berilmadi:", type(xato).__name__)
        try:
            yoz("Javobni to'liq bera olmadim. Qayta urinib ko'ring yoki savolni yozib yuboring.")
        except Exception:
            pass


def api(token, usul, **malumot):
    sorov = urllib.request.Request(f"https://api.telegram.org/bot{token}/{usul}",
                                   json.dumps(malumot).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(sorov, timeout=65) as j:
        return json.load(j)["result"]


def faylni_ol(token, file_id):
    yol = api(token, "getFile", file_id=file_id)["file_path"]
    with urllib.request.urlopen(f"https://api.telegram.org/file/bot{token}/{yol}", timeout=60) as j:
        malumot = j.read(MAX_OVOZ_BAYT + 1)
    if len(malumot) > MAX_OVOZ_BAYT:
        raise ValueError("Fayl juda katta")
    return malumot


def ovoz_yubor(token, chat, ogg):
    chegara = uuid.uuid4().hex
    tana = (f'--{chegara}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{chat}\r\n'
            f'--{chegara}\r\nContent-Disposition: form-data; name="voice"; filename="javob.ogg"\r\n'
            "Content-Type: audio/ogg\r\n\r\n").encode() + ogg + f"\r\n--{chegara}--\r\n".encode()
    sorov = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendVoice", tana,
                                   {"Content-Type": f"multipart/form-data; boundary={chegara}"})
    urllib.request.urlopen(sorov, timeout=65).close()


def token_top():
    """Tokenni token.txt yoki .env faylidan oladi."""
    for fayl in (TOKEN_FAYL, ENV_FAYL):
        if fayl.exists():
            topildi = re.search(r"\d{6,}:[\w-]{30,}", fayl.read_text(encoding="utf-8-sig", errors="replace"))
            if topildi:
                return topildi.group()
    return None


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    token = token_top()
    if not token:
        print(".env yoki token.txt fayliga BotFather bergan tokenni qo'ying va saqlang.")
        return
    try:
        baza = Baza(JADVAL)
    except Exception as xato:
        print(f"{JADVAL.name} o'qilmadi ({type(xato).__name__}). Fayl bot papkasida turganini va varaqlari joyidaligini tekshiring.")
        return
    ovoz = Ovoz()
    if ovoz.kamchilik():
        print("Ovozli yordamchi o'chiq:", ovoz.kamchilik())
    if not ai.kalit():
        print("Erkin suhbat o'chiq: .env faylida OPENROUTER_TOKEN yo'q. Qo'ysangiz, o'zi yoqiladi.")
    ishchilar = ThreadPoolExecutor(max_workers=8)
    keyingi = 0
    ulangan = False
    while True:
        try:
            if not ulangan:
                print(f"Bot ishlayapti: @{api(token, 'getMe')['username']}. To'xtatish uchun oynani yoping.")
                ulangan = True
            for y in api(token, "getUpdates", offset=keyingi, timeout=50, allowed_updates=["message"]):
                keyingi = y["update_id"] + 1
                xabar = y.get("message")
                if xabar and xabar["chat"]["type"] == "private":
                    ishchilar.submit(xabarni_bajar, token, baza, ovoz, xabar)
        except urllib.error.HTTPError as xato:
            if xato.code in (401, 404):
                print("Token noto'g'ri. .env yoki token.txt faylini tekshiring.")
                return
            if xato.code == 409:
                print("Bot boshqa oynada ham yoqilgan. Bittasini yoping.")
            else:
                print("Telegram xatosi:", xato.code)
            time.sleep(5)
        except Exception as xato:  # tarmoqdagi hech qanday uzilish botni to'xtatmasin
            print("Internet bilan muammo, qayta urinaman:", type(xato).__name__)
            time.sleep(5)


if __name__ == "__main__":
    main()
