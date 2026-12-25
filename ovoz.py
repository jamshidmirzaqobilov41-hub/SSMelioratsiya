"""Ovozli yordamchi: nutqni matnga (TinyASR) va matnni nutqqa (Gapiring) aylantiradi.

Hammasi shu kompyuterda ishlaydi. Node.js va FFmpeg kerak, modellar ovoz/ papkasida.
"""
import base64
import json
import re
import shutil
import subprocess
import threading
from pathlib import Path

MODELLAR = Path(__file__).resolve().parent / "ovoz"
MAX_SONIYA = 60
HZ = 24000
OYNASIZ = getattr(subprocess, "CREATE_NO_WINDOW", 0)

BIRLIK = ["", "bir", "ikki", "uch", "to'rt", "besh", "olti", "yetti", "sakkiz", "to'qqiz"]
ONLIK = ["", "o'n", "yigirma", "o'ttiz", "qirq", "ellik", "oltmish", "yetmish", "sakson", "to'qson"]
OYLAR = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr"]
SON_SOZ = {s.replace("'", ""): i for i, s in enumerate(BIRLIK) if s}
SON_SOZ.update({s.replace("'", ""): i * 10 for i, s in enumerate(ONLIK) if s})

# Nutq modeli yangi alifboda yozadi (Çirçiq, Böka), odatdagi yozuvga o'giramiz
YANGI_ALIFBO = str.maketrans({"ç": "ch", "Ç": "Ch", "ş": "sh", "Ş": "Sh", "ö": "o'", "Ö": "O'", "ğ": "g'", "Ğ": "G'",
                              "ʼ": "'", "ʻ": "'", "’": "'", "‘": "'"})

KIRILL = dict(zip("абвгдезийклмнопрстуфхъьэқғҳўыё",
                  ["a", "b", "v", "g", "d", "e", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s",
                   "t", "u", "f", "x", "'", "", "e", "q", "g'", "h", "o'", "i", "yo"]))
KIRILL.update({"ж": "j", "ц": "s", "ч": "ch", "ш": "sh", "щ": "sh", "ю": "yu", "я": "ya"})
KIRILL.update({k.upper(): v.capitalize() for k, v in list(KIRILL.items())})


def lotincha(matn):
    """Kirill va yangi alifbodagi matnni odatdagi lotin yozuviga o'giradi."""
    return "".join(KIRILL.get(h, h) for h in matn.translate(YANGI_ALIFBO))


class OvozXato(Exception):
    """Ovozni qayta ishlab bo'lmadi."""


def son_soz(n):
    """151 -> bir yuz ellik bir"""
    if n == 0:
        return "nol"
    qism = []
    if n >= 1000:
        qism += [son_soz(n // 1000), "ming"]
        n %= 1000
    if n >= 100:
        qism += [BIRLIK[n // 100], "yuz"]
        n %= 100
    qism += [ONLIK[n // 10], BIRLIK[n % 10]]
    return " ".join(q for q in qism if q)


def tartib_soz(n):
    """8 -> sakkizinchi, 2 -> ikkinchi"""
    s = son_soz(n)
    return s + ("nchi" if s[-1] in "aeiou" else "inchi")


def metr_soz(qiymat):
    """4.12 -> to'rt metr o'n ikki santimetr"""
    metr, sm = divmod(round(qiymat * 100), 100)
    qism = []
    if metr:
        qism.append(f"{son_soz(metr)} metr")
    if sm or not metr:
        qism.append(f"{son_soz(sm)} santimetr")
    return " ".join(qism)


def oy_soz(oy):
    """09.2025 -> sentabr"""
    try:
        return OYLAR[int(oy.split(".")[0]) - 1]
    except (ValueError, IndexError):
        return "joriy oy"


def _son_qiymati(soz):
    s = re.sub(r"[^a-z]", "", lotincha(soz).lower())
    for qoshimcha in ("", "inchi", "nchi"):
        if s.endswith(qoshimcha):
            asos = s[:len(s) - len(qoshimcha)] if qoshimcha else s
            if asos in SON_SOZ or asos in ("yuz", "ming"):
                return asos
    return None


def sonlarni_raqamga(matn):
    """So'z bilan aytilgan sonlarni raqamga aylantiradi: "bir yuz ellik birinchi quduq" -> "151 quduq"."""
    if re.search(r"\d", matn):
        return matn
    natija, jami, joriy, oxirgi = [], 0, 0, None

    def yop():
        nonlocal jami, joriy, oxirgi
        if oxirgi is not None:
            natija.append(str(jami + joriy))
        jami, joriy, oxirgi = 0, 0, None

    for soz in matn.split():
        s = _son_qiymati(soz)
        if s is None:
            yop()
            natija.append(soz)
        elif s == "ming":
            jami, joriy, oxirgi = (joriy or 1) * 1000, 0, 1000
        elif s == "yuz":
            if joriy >= 10:
                yop()
            joriy, oxirgi = (joriy or 1) * 100, 100
        else:
            v = SON_SOZ[s]
            # o'nlikdan keyin faqat birlik keladi, birlikdan keyin yangi son boshlanadi
            if oxirgi is not None and (oxirgi < 10 or (oxirgi < 100 and v >= 10)):
                yop()
            joriy, oxirgi = joriy + v, v
    yop()
    return " ".join(natija)


def _kasr_soz(butun, kasr):
    """0,96 -> nol butun yuzdan to'qson olti"""
    maxraj = {1: "o'ndan", 2: "yuzdan", 3: "mingdan"}[len(kasr)]
    return f"{son_soz(int(butun))} butun {maxraj} {son_soz(int(kasr))}"


def _gap_sonlari(gap):
    """Bitta gapdagi hamma raqamni so'zga aylantiradi."""
    qosh = r"(?:\s?(gacha|ga|dan|da|ni|dir)(?![a-z']))?"
    metrli = re.search(r"\d\s*(?:m|metr)(?![a-z'])|metr|chuqurlik|sath", gap, re.I)

    def kasr(m):
        butun, k, birlik, qoshimcha, keyin = m[1], m[2], m[3], m[4] or "", gap_[m.end():].lstrip().lower()
        if birlik or (metrli and len(k) <= 2 and not keyin.startswith(("qism", "foiz", "%", "barobar", "baravar", "gramm", "santimetr", "sm", "km", "kilo", "gektar", "tonna", "ming", "million", "mln", "daraja", "kub"))):
            return metr_soz(float(f"{butun}.{k}")) + qoshimcha
        return _kasr_soz(butun, k) + qoshimcha

    # 0,96 qismiga -> to'qson olti foiziga
    gap = re.sub(r"\b0[.,](\d\d)\s+qism", lambda m: f"{son_soz(int(m[1]))} foiz", gap)
    # 09.2025 -> ikki ming yigirma beshinchi yil sentabr
    gap = re.sub(r"\b(0?[1-9]|1[0-2])\.(20\d\d)\b(?:\s*oyi?)?",
                 lambda m: f"{tartib_soz(int(m[2]))} yil {OYLAR[int(m[1]) - 1]} oyi", gap)
    gap = re.sub(r"\b(20\d\d)[- ]?yil", lambda m: f"{tartib_soz(int(m[1]))} yil", gap)
    gap = re.sub(r"\b(III|II|I)(?=[- ]+dekada)", lambda m: {"I": "birinchi", "II": "ikkinchi", "III": "uchinchi"}[m[1]], gap)
    gap_ = gap
    gap = re.sub(rf"(\d+)[.,](\d{{1,3}})(?!\d)(?:\s*(metr|m)(?![a-z'](?<!g)(?<!d)(?<!n)))?{qosh}", kasr, gap)
    gap = re.sub(r"(\d+)\s*%", lambda m: f"{son_soz(int(m[1]))} foiz", gap)
    gap = re.sub(r"(\d+)\s*(?:-|–)\s*(\d+)", lambda m: f"{son_soz(int(m[1]))} {m[2]}", gap)
    gap = re.sub(r"(\d+)-(?=[a-z])", lambda m: tartib_soz(int(m[1])) + " ", gap, flags=re.I)
    gap = re.sub(r"(\d+)\s*(m|sm)(?![a-z'])", lambda m: f"{son_soz(int(m[1]))} {'metr' if m[2] == 'm' else 'santimetr'}", gap)
    return re.sub(r"\d+", lambda m: son_soz(int(m[0])) if len(m[0]) < 7 else " ".join(son_soz(int(x)) for x in m[0]), gap)


def oqishga_tayyorla(matn, chegara=600):
    """Matnni ovoz modeli adashmaydigan qisqa gaplarga bo'ladi: raqamsiz, belgisiz."""
    matn = lotincha(matn)
    matn = re.sub(r"\b([1-9]\d{0,2})[ \u00a0](\d{3})\b(?=\s+ta\b)", r"\1\2", matn)  # 1 293 ta -> 1293 ta
    matn = re.sub(r"(\d[\d.,–-]*)\s*g\s*/\s*l\b", r"litriga \1 gramm", matn)
    matn = re.sub(r"\s*[(\[]\s*|\s+[—–-]\s+|\s*;\s*", ", ", matn).replace(")", "").replace("]", "")
    matn = re.sub(r"[^\w\s.,!?:'%/–-]", "", matn)
    natija, jami = [], 0
    for gap in re.split(r"(?<=[!?])\s+|(?<=[^\d]\.)\s+|(?<=\d\.)\s+(?=[A-Z])|\n+", matn):
        gap = _gap_sonlari(gap.strip())
        gap = re.sub(r"\s+", " ", re.sub(r"[/:]", ", ", gap).replace("_", " "))
        gap = re.sub(r"\s+([,.!?])", r"\1", re.sub(r",(\s*,)+", ",", gap)).strip(" ,-")
        if not re.search(r"\w", gap):
            continue
        if natija and jami + len(gap) > chegara:
            natija.append("Davomini matndan o'qing.")
            break
        jami += len(gap)
        # uzun gap vergulidan bo'linadi: model uzun matnda adashadi
        bolak = ""
        for qism in re.split(r"(?<=,)\s+", gap):
            if bolak and len(bolak) + len(qism) > 110:
                natija.append(bolak.rstrip(",") + ("" if bolak[-1] in ".!?" else "."))
                bolak = ""
            bolak = f"{bolak} {qism}".strip()
        natija.append(bolak if bolak[-1] in ".!?" else bolak.rstrip(",") + ".")
    return natija


def _ffmpeg(audio, *chiqish, kirish=()):
    j = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", *kirish, "-i", "pipe:0",
                        *chiqish, "pipe:1"], input=audio, capture_output=True, timeout=40, creationflags=OYNASIZ)
    if j.returncode or not j.stdout:
        raise OvozXato("Audio formatini o'qib bo'lmadi")
    return j.stdout


def _jimlik(x):
    """(gap ichidagi eng uzun jimlik soniyada, jimliklari 0,4 soniyagacha qisqartirilgan ovoz)"""
    import numpy as np
    n = HZ // 50
    kadr = x[:len(x) // n * n].reshape(-1, n)
    ovozli = np.flatnonzero(np.sqrt((kadr ** 2).mean(1)) > 0.01)
    if not len(ovozli):
        return len(x) / HZ, x
    saqla = [i for a, b in zip(ovozli, ovozli[1:]) for i in range(a, min(b, a + 20))]
    saqla += range(ovozli[-1], min(len(kadr), ovozli[-1] + 6))
    saqla = [*range(max(0, ovozli[0] - 3), ovozli[0]), *saqla]
    return int(np.diff(ovozli).max(initial=1) - 1) / 50, kadr[saqla].reshape(-1)


class Ovoz:
    def __init__(self):
        self._tanigich = None
        self._tts = None
        self._stt_qulf = threading.Lock()
        self._tts_qulf = threading.Lock()

    @staticmethod
    def kamchilik():
        """Ishlashi uchun nima yetishmasligini aytadi, hammasi joyida bo'lsa None."""
        for dastur in ("node", "ffmpeg"):
            if not shutil.which(dastur):
                return f"{dastur} dasturi topilmadi"
        if not (MODELLAR / "stt/stt.tzf").exists() or not (MODELLAR / "tts/bundle.json").exists():
            return "ovoz/ papkasida modellar yo'q"
        return None

    def _qator(self, soniya):
        """Tanigichdan bitta javob o'qiydi. Vaqti o'tsa, uni to'xtatadi."""
        soat = threading.Timer(soniya, self._tanigich.kill)
        soat.start()
        try:
            qator = self._tanigich.stdout.readline()
        finally:
            soat.cancel()
        if not qator:
            raise OvozXato("Nutqni tanish dasturi javob bermadi")
        return json.loads(qator)

    def _tanigichni_yoq(self):
        if self._tanigich is None or self._tanigich.poll() is not None:
            self._tanigich = subprocess.Popen(
                ["node", str(MODELLAR / "recognizer.cjs"), str(MODELLAR / "stt")],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=OYNASIZ)
            if not self._qator(60).get("ready"):
                raise OvozXato("Nutq modeli yuklanmadi")

    def tani(self, audio):
        """Ovozli xabarni matnga aylantiradi."""
        pcm = _ffmpeg(audio, "-t", str(MAX_SONIYA), "-ac", "1", "-ar", "16000", "-f", "f32le")
        with self._stt_qulf:
            try:
                self._tanigichni_yoq()
                self._tanigich.stdin.write(json.dumps({"audio": base64.b64encode(pcm).decode()}).encode() + b"\n")
                self._tanigich.stdin.flush()
                natija = self._qator(90)
            except BaseException:
                self.yop()
                raise
        if "error" in natija:
            raise OvozXato("Ovozni tanib bo'lmadi")
        return natija["text"].translate(YANGI_ALIFBO)

    def _tts_yukla(self):
        import numpy as np
        from gapiring.engine import PocketONNX

        class Gapiruvchi(PocketONNX):
            def voice_state(self, voice):  # ovoz namunasi .npy emas, .bin faylda
                if voice not in self.voices:
                    namuna = np.fromfile(self.dir / "voices" / f"{voice}.bin", "<f4")
                    self.voices[voice] = self._main(
                        np.zeros((1, 0, self.ldim), np.float32),
                        namuna.reshape(self.meta["voice_shapes"][voice]),
                        self._init(self.meta["flow_lm_state_manifest"]))[2]
                return self.voices[voice]

        self._tts = Gapiruvchi(MODELLAR / "tts", suffix="_int8", threads=2, normalize="literary")

    def _gap_ovozi(self, gap):
        """Bitta gapni o'qiydi. Ovoz to'xtab qolsa yoki cho'zilib ketsa, boshqa urinish bilan qayta o'qiydi."""
        import numpy as np
        eng = None
        for urinish in range(3):
            bolaklar = list(self._tts.speak(gap, voice="f1", role="assistant", manner="warm", seed=urinish))
            if not bolaklar:
                continue
            x = np.concatenate(bolaklar)
            jim, qisqa = _jimlik(x)
            # oddiy nutqda bir soniyada 10-20 harf aytiladi
            ortiqcha = max(0.0, len(qisqa) / HZ - len(gap) / 8 - 1.5)
            yetmagan = max(0.0, len(gap) / 28 - len(qisqa) / HZ)
            ball = max(0.0, jim - 0.7) + ortiqcha + yetmagan
            if eng is None or ball < eng[0]:
                eng = ball, qisqa
            if ball < 0.3:
                break
            print(f"Ovoz qayta o'qilmoqda ({urinish + 1}): jimlik {jim:.1f}s, uzunlik {len(x) / HZ:.1f}s")
        return eng[1] if eng else None

    def gapir(self, matn):
        """Matnni Telegram ovozli xabari (OGG/Opus) qilib qaytaradi."""
        import numpy as np
        with self._tts_qulf:
            if self._tts is None:
                self._tts_yukla()
            gaplar = [o for g in oqishga_tayyorla(matn) if (o := self._gap_ovozi(g)) is not None]
        if not gaplar:
            raise OvozXato("Ovoz hosil bo'lmadi")
        tanaffus = np.zeros(int(0.3 * HZ), np.float32)
        audio = np.concatenate([b for g in gaplar for b in (g, tanaffus)])
        return _ffmpeg(audio.astype("<f4", copy=False).tobytes(),
                       "-c:a", "libopus", "-b:a", "32k", "-f", "ogg",
                       kirish=("-f", "f32le", "-ar", str(HZ), "-ac", "1"))

    def yop(self):
        if self._tanigich is not None:
            self._tanigich.kill()
            self._tanigich.wait()
            self._tanigich = None
