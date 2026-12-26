import json, os, re, html, time
import urllib.request, urllib.parse
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone, timedelta
import xml.etree.ElementTree as ET

# Секреты здесь не пишем: они берутся из настроек Bothost
TOKEN = os.environ.get("BOT_TOKEN", "").strip()
API_KEY = os.environ.get("API_KEY", "").strip()
owner = os.environ.get("OWNER_ID", "").strip()
OWNER_ID = int(owner) if owner.isdigit() else 0
CHAT_ID = "-1005849884391"
MODEL = "deepseek-v4"
DEFAULT_FEED = "https://ria.ru/export/rss2/archive/index.xml"
# Bothost сохраняет эту папку между пересборками
SETTINGS = os.path.join(os.environ.get("DATA_DIR", "/app/data"), "settings.json")
BLOCKED = ("meduza", "novayagazeta")

# Основные правила. Из Телеграма их убрать нельзя, можно только добавить свои
RULES = (
    "Ты редактор телеграм-канала «СВОи люди». "
    "Перескажи новость своими словами, спокойно, до 700 знаков. "
    "Бери факты только из присланного текста, ничего не добавляй. "
    "Заявления сторон подавай как заявления: кто сказал. "
    "Военные действия называй СВО. Своего мнения не пиши."
)

# Подсказки перед публикацией. Это не юридическое заключение
CHECK = (
    "Ты помогаешь автору перечитать пост перед публикацией в России. "
    "Перечисли короткими пунктами места, которые стоит перепроверить, "
    "и процитируй каждое: утверждения без указания, кто это сказал; "
    "оценки действий армии или властей; цифры, имена и должности, "
    "которые надо сверить с источником; призывы, в том числе к миру; "
    "другие слова вместо «СВО». Если есть часть «Мнение автора», проверь и её. "
    "Текст поста не переписывай. Не пиши, что пост законен или безопасен. "
    "Если пунктов нет, напиши: явных мест не заметил."
)

# Оценка новостей моделью. Просим мало и коротко, чтобы сервер успевал ответить
RANK = (
    "Тебе дадут нумерованные заголовки для канала о СВО и жизни страны "
    "с упором на выход из кризиса. Темы канала: {topics}. "
    "Оцени каждый от 0 до 3: t - близость к темам, p - касается ли обычных людей, "
    "d - есть ли что обсудить, r - риск (оценки армии, призывы, потери). "
    "Ответь только JSON-массивом: "
    '[{{"n":1,"t":2,"p":0,"d":1,"r":0}}]'
)
DEFAULT_TOPICS = ["СВО", "переговоры", "перемирие", "санкции", "экономика", "цены"]
PEOPLE = ["цен", "тариф", "пенси", "выплат", "зарплат", "тепл", "электр",
          "топлив", "бензин", "мобилиз", "налог", "ипотек", "жиль"]

# Расписание, всё по московскому времени. Дни: 0 = понедельник
MSK = timezone(timedelta(hours=3))
DAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
DEFAULT_SLOTS = {"days": [1, 4], "time": "01:00"}
DEFAULT_REMIND = "00:00"

DEFAULT_DIGEST = {"days": [0, 1, 2, 3, 4, 5, 6], "time": "06:00", "on": True}

# Рубрики из контент-плана. Модель пишет только факты, оценку и вывод - автор
RUBRICS = {
    "разбор": ("Разбор",
               "Это рубрика «Разбор». Напиши только часть «Факт»: что произошло, "
               "кто это сказал, что пока не подтверждено. До 1000 знаков. "
               "Оценку и вывод не пиши."),
    "спокойно": ("Спокойно о главном",
                 "Это рубрика «Спокойно о главном». Простыми словами, без "
                 "тревожного тона: что известно, что пока неизвестно и как это "
                 "касается обычных людей, только если об этом есть в тексте. "
                 "До 900 знаков. Оценку и вывод не пиши."),
}

HELP = (
    "ссылка на статью - черновик по ней\n"
    "разбор 2 или спокойно 2 - черновик в рубрике (можно со ссылкой)\n"
    "правка: короче - переделать черновик\n"
    "верни - отменить последнюю правку\n"
    "оценка: текст и вывод: текст - для рубрик\n"
    "сводка - настройки утреннего топ-5\n"
    "сводка: 07:30 или сводка: пн ср пт 08:00\n"
    "сводка выкл\n"
    "статистика - посты за неделю (статистика месяц - за 30 дней)\n"
    "очередь - посты, ждущие расписания\n"
    "убери из очереди НОМЕР\n"
    "слоты - дни и время публикации\n"
    "слоты: вт пт 01:00 - изменить\n"
    "напоминание: 21:00 - когда напоминать о пустой очереди\n"
    "напоминание выкл\n"
    "важное - пять главных новостей\n"
    "темы - список тем для отбора\n"
    "темы: СЛОВА ЧЕРЕЗ ЗАПЯТУЮ - заменить темы\n"
    "новости - свежие заголовки\n"
    "источники - список лент\n"
    "добавь источник АДРЕС - добавить RSS-ленту\n"
    "убери источник НОМЕР\n"
    "правила - все правила\n"
    "правило: ТЕКСТ - добавить правило\n"
    "убери правило НОМЕР\n"
    "сброс правил - убрать все добавленные\n"
    "проверка - включить или выключить подсказки перед публикацией\n\n"
    "Когда есть черновик, любое другое сообщение становится твоим мнением."
)

news, draft, number = [], None, 0
sources, extra, checking = [DEFAULT_FEED], [], True
topics, history = list(DEFAULT_TOPICS), []
queue, slots, remind, reminded = [], dict(DEFAULT_SLOTS), DEFAULT_REMIND, ""
digest, digested, log = dict(DEFAULT_DIGEST), "", []

def load_settings():
    global sources, extra, checking, topics, history
    global queue, slots, remind, reminded
    global digest, digested, log
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            data = json.load(f)
        sources = data["sources"] or [DEFAULT_FEED]
        extra = data["rules"]
        checking = data.get("check", True)
        topics = data.get("topics") or list(DEFAULT_TOPICS)
        history = data.get("history", [])
        queue = data.get("queue", [])
        slots = data.get("slots") or dict(DEFAULT_SLOTS)
        remind = data.get("remind", DEFAULT_REMIND)
        reminded = data.get("reminded", "")
        digest = data.get("digest") or dict(DEFAULT_DIGEST)
        digested = data.get("digested", "")
        log = data.get("log", [])
    except FileNotFoundError:
        pass
    except Exception as e:
        print("Не смог прочитать настройки:", e, flush=True)

def save_settings():
    try:
        os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump({"sources": sources, "rules": extra, "check": checking,
                       "topics": topics, "history": history[-40:],
                       "queue": queue, "slots": slots, "remind": remind,
                       "reminded": reminded, "digest": digest,
                       "digested": digested, "log": log[-300:]},
                      f, ensure_ascii=False)
    except OSError as e:
        say("Изменил, но не смог сохранить, после перезапуска пропадёт: %s" % e)

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=30).read()

def tg(method, **data):
    url = "https://api.telegram.org/bot" + TOKEN + "/" + method
    body = urllib.parse.urlencode(data).encode()
    return json.loads(urllib.request.urlopen(url, body, timeout=60).read())["result"]

def say(text):
    tg("sendMessage", chat_id=OWNER_ID, text=text[:4000])

def show_draft():
    buttons = {"inline_keyboard": [[
        {"text": "Опубликовать сейчас", "callback_data": "pub:%d" % number},
    ], [
        {"text": "В расписание", "callback_data": "plan:%d" % number},
        {"text": "Отмена", "callback_data": "no:%d" % number},
    ]]}
    tg("sendMessage", chat_id=OWNER_ID, text=draft["text"][:4000],
       reply_markup=json.dumps(buttons))
    try:
        show_facts()
    except Exception as e:
        say("Сверка не получилась (%s). Проверь другие источники сам." % e)
    if checking:
        show_check()

def show_facts():
    """Ищет похожие заголовки в других источниках"""
    own = source_name(draft["link"])
    found, read = {}, set()
    for url in sources:
        try:
            items = read_feed(url)
        except Exception:
            continue
        for title, link, _summary, _date in items:
            name = source_name(link)
            if name == own:
                continue
            read.add(name)
            if same_story(draft["title"], title):
                found.setdefault(name, "%s: %s\n%s" % (name, title, link))
    if found:
        say("Сверка: похожее пишут и другие. Открой и сравни цифры и слова.\n\n"
            + "\n\n".join(found.values()))
    elif read:
        say("Сверка: ВНИМАНИЕ, похожих заголовков у других (%s) не нашёл. "
            "Считай, что это пока пишет только %s. Перед публикацией проверь сам."
            % (", ".join(sorted(read)), own))
    else:
        say("Сверка не получилась: не с чем сравнить. Напиши «источники» "
            "и добавь ещё хотя бы один.")

def show_check():
    try:
        notes = ask_model(CHECK, draft["text"])
    except Exception as e:
        say("Проверка не получилась (%s). Перечитай черновик сам." % e)
        return
    say("Что перечитать перед публикацией:\n\n" + notes[:3500]
        + "\n\nЭто подсказка, а не юридическое заключение. "
          "Сомнительное покажи юристу.")

def clean(text):
    return html.unescape(re.sub(r"<[^>]+>", "", text or "")).strip()

def source_name(link):
    host = (urllib.parse.urlparse(link).hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    names = {"ria.ru": "РИА Новости", "tass.ru": "ТАСС",
             "kommersant.ru": "Коммерсантъ", "rbc.ru": "РБК",
             "rssexport.rbc.ru": "РБК"}
    return names.get(host, host)

def blocked(url):
    return any(word in url.lower() for word in BLOCKED)

def parse_date(text):
    try:
        d = parsedate_to_datetime(text)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None

def read_feed(url):
    items = []
    for i in ET.fromstring(get(url)).findall(".//item"):
        title = (i.findtext("title") or "").strip()
        link = (i.findtext("link") or "").strip()
        if title and link.startswith("http") and not blocked(link):
            items.append((title, link, clean(i.findtext("description")),
                          parse_date(i.findtext("pubDate"))))
    return items[:15]

def load_news():
    global news
    feeds, failed = [], []
    for url in sources:
        try:
            feeds.append(read_feed(url))
        except Exception:
            failed.append(source_name(url))
    # берём по одной новости из каждой ленты по очереди
    mixed = []
    for n in range(15):
        mixed += [feed[n] for feed in feeds if n < len(feed)]
    news = mixed[:max(10, min(len(feeds) * 4, 20))]
    if failed:
        say("Не открылись ленты: " + ", ".join(failed))
    if not news:
        say("Новостей нет.")
        return
    lines = ["%d. %s (%s)" % (n, t, source_name(link))
             for n, (t, link, _s, _d) in enumerate(news, 1)]
    say("\n\n".join(lines) + "\n\nПришли номер новости.")

def read_page(link):
    raw = get(link)
    code = "cp1251" if re.search(rb"charset=[\"']?windows-1251", raw[:3000], re.I) else "utf-8"
    return raw.decode(code, "replace")

def page_text(page):
    parts = re.findall(r'class="article__text"[^>]*>(.*?)</div>', page, re.S)
    if not parts:
        parts = re.findall(r"<p(?:\s[^>]*)?>(.*?)</p>", page, re.S)
    return "\n".join(clean(p) for p in parts).strip()[:6000]

def article(link):
    return page_text(read_page(link))

def page_title(page):
    m = (re.search(r'<meta[^>]*property="og:title"[^>]*content="([^"]*)"', page)
         or re.search(r"<title[^>]*>(.*?)</title>", page, re.S))
    return clean(m.group(1)) if m else ""

def words(title):
    return {w[:5] for w in re.findall(r"[а-яёa-z0-9]+", title.lower())
            if len(w) > 3}

def same_story(a, b):
    wa, wb = words(a), words(b)
    both = len(wa & wb)
    return both >= 3 and both / max(1, min(len(wa), len(wb))) >= 0.5

def freshness(moment, now):
    if not moment:
        return 1
    hours = (now - moment).total_seconds() / 3600
    return 3 if hours < 3 else 2 if hours < 8 else 1 if hours < 24 else 0

def topic_hits(text, words_list=None):
    text = text.lower()
    hits = 0
    for topic in (words_list or topics):
        t = topic.lower()
        # короткое слово (СВО) ищем целиком, длинное без окончания
        pattern = (r"\b%s\b" % re.escape(t) if len(t) <= 3
                   else r"\b" + re.escape(t[:max(4, len(t) - 2)]))
        hits += bool(re.search(pattern, text))
    return min(hits, 3)

def ask_scores(items):
    """Оценки моделью маленькими порциями, каждую пробуем два раза"""
    scores = {}
    for start in range(0, len(items), 6):
        text = "\n".join("%d. %s" % (n + 1, items[n]["title"])
                         for n in range(start, min(start + 6, len(items))))
        for attempt in (1, 2):
            try:
                raw = ask_model(RANK.format(topics=", ".join(topics)), text, 60)
                for x in json.loads(raw[raw.find("["):raw.rfind("]") + 1]):
                    scores[int(x["n"]) - 1] = x
                break
            except Exception as e:
                print("Оценка, попытка %d: %s" % (attempt, e), flush=True)
                if attempt == 2:
                    raise
                time.sleep(3)
    return scores

def show_top():
    global news
    say("Отбираю новости, подожди.")
    now = datetime.now(timezone.utc)
    pool, failed = [], []
    for url in sources:
        try:
            for title, link, summary, date in read_feed(url):
                pool.append({"title": title, "link": link, "summary": summary,
                             "date": date, "src": source_name(link)})
        except Exception:
            failed.append(source_name(url))
    if failed:
        say("Не открылись ленты: " + ", ".join(failed))
    if not pool:
        say("Новостей нет.")
        return
    pool = [x for x in pool if freshness(x["date"], now)] or pool
    # сначала бот сам считает простые признаки
    for x in pool:
        x["names"] = {y["src"] for y in pool if same_story(x["title"], y["title"])}
        x["names"].add(x["src"])
        x["topic"] = topic_hits(x["title"] + " " + x["summary"])
        x["people"] = any(w in x["title"].lower() for w in PEOPLE)
        x["fresh"] = freshness(x["date"], now)
        x["old"] = any(same_story(x["title"], h) for h in history)
        x["base"] = (2 * x["topic"] + 2 * x["people"] + x["fresh"]
                     + 2 * (len(x["names"]) - 1) - 4 * x["old"])
    pool.sort(key=lambda x: -x["base"])
    unique = []
    for x in pool:
        if not any(same_story(x["title"], u["title"]) for u in unique):
            unique.append(x)
    best = unique[:12]
    # потом модель оценивает только лучшие
    try:
        scores, problem = ask_scores(best), ""
    except Exception as e:
        scores, problem = {}, str(e)
    for n, x in enumerate(best):
        sc = scores.get(n, {})
        x["sc"] = sc
        x["total"] = (x["base"] + 2 * sc.get("t", 0) + 1.5 * sc.get("p", 0)
                      + sc.get("d", 0))
    top = sorted(best, key=lambda x: -x["total"])[:5]
    news = [(x["title"], x["link"], x["summary"], x["date"]) for x in top]
    lines = []
    for n, x in enumerate(top, 1):
        sc = x["sc"]
        marks = []
        if x["topic"] or sc.get("t", 0) >= 2: marks.append("по теме")
        if x["people"] or sc.get("p", 0) >= 2: marks.append("касается людей")
        if sc.get("d", 0) >= 2: marks.append("есть что обсудить")
        if len(x["names"]) > 1: marks.append("пишут несколько источников")
        if x["fresh"] >= 2: marks.append("свежая")
        if x["old"]: marks.append("похожее уже было")
        line = "%d. %s (%s)\n%s" % (n, x["title"], x["src"], ", ".join(marks))
        if sc.get("r", 0) >= 2:
            line += "\nОсторожно: рискованная тема."
        lines.append(line)
    text = "Главное сейчас:\n\n" + "\n\n".join(lines)
    if problem:
        text += ("\n\nМодель не ответила (%s), поэтому отобрал сам по темам, "
                 "свежести и повторам. Это грубее." % problem)
    say(text + "\n\nПришли номер новости.")

def show_sources():
    lines = ["%d. %s\n%s" % (n, source_name(u), u)
             for n, u in enumerate(sources, 1)]
    say("Источники:\n" + "\n".join(lines))

def show_rules():
    text = "Основные (не убираются):\n" + RULES
    if extra:
        text += "\n\nТвои:\n" + "\n".join(
            "%d. %s" % (n, r) for n, r in enumerate(extra, 1))
    say(text)

def add_source(url):
    if blocked(url):
        say("Этот ресурс не добавляю: по твоему правилу на него не ссылаемся.")
        return
    if not url.startswith(("http://", "https://")):
        say("Адрес должен начинаться с https://")
        return
    if url in sources:
        say("Такой источник уже есть.")
        return
    try:
        found = read_feed(url)
    except Exception:
        found = []
    if not found:
        say("Не получилось прочитать ленту. Нужен адрес RSS, а не обычной страницы.")
        return
    sources.append(url)
    save_settings()
    say("Добавил. Первый заголовок оттуда: " + found[0][0])

def now_msk():
    return datetime.now(MSK)

def when(moment):
    return "%s %s в %s МСК" % (DAYS[moment.weekday()],
                              moment.strftime("%d.%m"), moment.strftime("%H:%M"))

def at_time(day, clock):
    hour, minute = map(int, clock.split(":"))
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0)

def parse_clock(text):
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", text.strip())
    return "%02d:%s" % (int(m.group(1)), m.group(2)) if m else None

def next_slot(skip_busy):
    now = now_msk()
    busy = {item["at"] for item in queue} if skip_busy else set()
    for d in range(400):
        slot = at_time(now + timedelta(days=d), slots["time"])
        if (slot.weekday() in slots["days"] and slot > now
                and slot.isoformat() not in busy):
            return slot

def show_queue():
    if not queue:
        say("Очередь пуста. Ближайший слот: " + when(next_slot(False)))
        return
    lines = ["%d. %s\n%s" % (n, when(datetime.fromisoformat(x["at"])), x["title"])
             for n, x in enumerate(queue, 1)]
    say("В очереди:\n\n" + "\n\n".join(lines))

def show_slots():
    say("Публикация: %s в %s МСК.\nНапоминание: %s" % (
        ", ".join(DAYS[d] for d in slots["days"]), slots["time"],
        remind + " МСК" if remind else "выключено"))

def set_slots(text):
    found = re.findall(r"[а-я]+|\d{1,2}:\d\d", text)
    days = sorted({DAYS.index(w) for w in found if w in DAYS})
    clocks = [c for c in map(parse_clock, found) if c]
    wrong = [w for w in found if w not in DAYS and ":" not in w and w != "в"]
    if not days or len(clocks) != 1 or wrong:
        say("Напиши так: слоты: вт пт 01:00")
        return
    slots.update(days=days, time=clocks[0])
    save_settings()
    show_slots()
    if queue:
        say("Посты, уже стоящие в очереди, выйдут в прежнее время.")

def add_log(title, how):
    log.append({"at": now_msk().isoformat(), "title": title, "how": how})

def show_stats(days):
    since = now_msk() - timedelta(days=days)
    posts = [x for x in log if datetime.fromisoformat(x["at"]) >= since]
    lines = ["За %d дней вышло постов: %d" % (days, len(posts))]
    if posts:
        planned = sum(x["how"] == "plan" for x in posts)
        lines.append("По расписанию: %d, сразу: %d" % (planned, len(posts) - planned))
        counts = {t: sum(topic_hits(x["title"], [t]) > 0 for x in posts)
                  for t in topics}
        hits = ["%s: %d" % (t, n) for t, n in counts.items() if n]
        if hits:
            lines.append("Темы по заголовкам: " + ", ".join(hits))
        lines.append("\n" + "\n".join("- " + x["title"] for x in posts[-10:]))
    lines.append("\nВ очереди: %d" % len(queue))
    say("\n".join(lines))

def show_digest():
    if not digest["on"]:
        say("Утренняя сводка выключена. Включить: сводка: 06:00")
        return
    days = ("каждый день" if len(digest["days"]) == 7
            else ", ".join(DAYS[d] for d in digest["days"]))
    say("Сводка: %s в %s МСК." % (days, digest["time"]))

def set_digest(text):
    found = re.findall(r"[а-я]+|\d{1,2}:\d\d", text)
    days = sorted({DAYS.index(w) for w in found if w in DAYS})
    clocks = [c for c in map(parse_clock, found) if c]
    wrong = [w for w in found if w not in DAYS and ":" not in w and w != "в"]
    if len(clocks) != 1 or wrong:
        say("Напиши так: сводка: 07:30 или сводка: пн ср пт 08:00")
        return
    digest.update(days=days or list(range(7)), time=clocks[0], on=True)
    save_settings()
    show_digest()

def digest_due():
    global digested
    now = now_msk()
    moment = at_time(now, digest["time"])
    late = now - moment
    today = now.date().isoformat()
    if (digest["on"] and digested != today and now.weekday() in digest["days"]
            and timedelta(0) <= late <= timedelta(hours=3)):
        digested = today  # сначала отметка, чтобы не присылать по кругу
        save_settings()
        say("Доброе утро! Сводка:")
        show_top()

def publish_due():
    """Вызывается в каждом круге: публикует по расписанию и напоминает"""
    global reminded
    now = now_msk()
    for item in list(queue):
        slot = datetime.fromisoformat(item["at"])
        if slot > now:
            continue
        if now - slot > timedelta(minutes=30):
            say("Пропущен слот %s, сам не публикую. Вот текст:\n\n%s"
                % (when(slot), item["text"]))
            queue.remove(item)
            save_settings()
        else:
            tg("sendMessage", chat_id=CHAT_ID, text=item["text"][:4000])
            queue.remove(item)
            add_log(item["title"], "plan")
            save_settings()
            say("Опубликовано по расписанию: " + item["title"])
    if not remind:
        return
    slot = next_slot(False)
    moment = at_time(slot, remind)
    if moment >= slot:
        moment -= timedelta(days=1)
    key = slot.isoformat()
    if now >= moment and reminded != key and all(x["at"] != key for x in queue):
        say("В очереди нет поста на %s. Напиши «важное», чтобы выбрать новость."
            % when(slot))
        reminded = key
        save_settings()

def command(text):
    global checking, remind, reminded
    low = text.lower()
    if low == "сводка":
        show_digest()
    elif low == "сводка выкл":
        digest["on"] = False
        save_settings()
        show_digest()
    elif low.startswith("сводка:"):
        set_digest(low[7:])
    elif low in ("статистика", "статистика неделя"):
        show_stats(7)
    elif low == "статистика месяц":
        show_stats(30)
    elif low == "очередь":
        show_queue()
    elif re.fullmatch(r"убери из очереди \d+", low):
        n = int(low.split()[-1])
        if 1 <= n <= len(queue):
            gone = queue.pop(n - 1)
            save_settings()
            say("Убрал из очереди: " + gone["title"])
        else:
            say("Нет поста с таким номером.")
    elif low == "слоты":
        show_slots()
    elif low.startswith("слоты:"):
        set_slots(low[6:])
    elif low == "напоминание":
        show_slots()
    elif low == "напоминание выкл":
        remind = ""
        save_settings()
        say("Напоминание выключено.")
    elif low.startswith("напоминание:"):
        clock = parse_clock(low.split(":", 1)[1])
        if clock:
            remind, reminded = clock, ""
            save_settings()
            show_slots()
        else:
            say("Напиши так: напоминание: 21:00")
    elif low == "важное":
        show_top()
    elif low == "темы":
        say("Темы: " + ", ".join(topics))
    elif re.match(r"темы\s*:", low):
        new = [w.strip() for w in text.split(":", 1)[1].split(",") if w.strip()]
        if new:
            topics[:] = new[:12]
            save_settings()
            say("Темы: " + ", ".join(topics))
        else:
            say("Напиши так: темы: переговоры, перемирие, цены")
    elif low in ("новости", "/news"):
        load_news()
    elif low in ("помощь", "/help", "/start"):
        say(HELP)
    elif low == "источники":
        show_sources()
    elif low.startswith("добавь источник"):
        add_source(text[len("добавь источник"):].strip(" :"))
    elif re.fullmatch(r"убери источник \d+", low):
        n = int(low.split()[-1])
        if not 1 <= n <= len(sources):
            say("Нет источника с таким номером.")
        elif len(sources) == 1:
            say("Это последний источник, сначала добавь другой.")
        else:
            gone = sources.pop(n - 1)
            save_settings()
            say("Убрал: " + gone)
    elif low == "проверка":
        checking = not checking
        save_settings()
        say("Подсказки включены." if checking else "Подсказки выключены.")
    elif low == "правила":
        show_rules()
    elif re.match(r"(правил[оа]\s*:|добавь правило)", low):
        start = re.match(r"(правил[оа]\s*:|добавь правило)", low).end()
        rule = text[start:].strip(" :")
        if rule:
            extra.append(rule)
            save_settings()
            say("Добавил правило %d." % len(extra))
        else:
            say("Напиши так: правило: текст правила")
    elif re.fullmatch(r"убери правило \d+", low):
        n = int(low.split()[-1])
        if 1 <= n <= len(extra):
            gone = extra.pop(n - 1)
            save_settings()
            say("Убрал: " + gone)
        else:
            say("Нет правила с таким номером.")
    elif low == "сброс правил":
        extra.clear()
        save_settings()
        say("Твои правила убраны, остались основные.")
    elif low.startswith(("источник", "убери ", "правило", "сброс",
                         "слоты", "напоминание", "очередь",
                         "сводка", "статистика")):
        say("Не понял команду.\n\n" + HELP)
    else:
        return False
    return True

def ask_model(system, user, wait=180):
    body = json.dumps({"model": MODEL, "messages": [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]}).encode()
    req = urllib.request.Request(
        "https://api.mashagpt.ru/v1/chat/completions", data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + API_KEY})
    reply = json.loads(urllib.request.urlopen(req, timeout=wait).read())
    return reply["choices"][0]["message"]["content"].strip()

def write_post(title, text, rubric=""):
    task = [RULES]
    if rubric:
        task.append(RUBRICS[rubric][1] + " Это важнее ограничения в 700 знаков.")
    return ask_model("\n".join(task + extra), title + "\n\n" + text)

def new_draft(title, link, source, rubric):
    global draft, number
    post = write_post(title, source, rubric)
    number += 1
    draft = {"body": post, "link": link, "opinion": "", "verdict": "",
             "title": title, "source": source, "rubric": rubric, "prev": []}
    build()
    show_draft()
    if rubric:
        say("Теперь твоя часть. Напиши «оценка: ...», потом «вывод: ...».")

def from_news(n, rubric=""):
    if not 1 <= n <= len(news):
        say("Нет новости с таким номером. Напиши «новости» или «важное».")
        return
    title, link, summary, _date = news[n - 1]
    say("Пишу черновик, подожди.")
    try:
        source = article(link)
    except Exception:
        source = ""
    if len(source) < 200:
        source = summary
    if not source:
        say("Не смог прочитать статью, выбери другую.")
        return
    new_draft(title, link, source, rubric)

def from_link(link, rubric=""):
    if blocked(link):
        say("Этот ресурс в посты не беру: ни цитат, ни упоминаний.")
        return
    if (urllib.parse.urlparse(link).hostname or "") in ("t.me", "telegram.me"):
        say("Ссылки на Телеграм я не читаю. Пришли ссылку на статью.")
        return
    say("Читаю статью, подожди.")
    try:
        page = read_page(link)
    except Exception as e:
        say("Не открыл страницу: %s" % e)
        return
    source = page_text(page)
    if len(source) < 200:
        say("Не смог прочитать текст статьи. Попробуй другую ссылку.")
        return
    new_draft(page_title(page) or source[:80], link, source, rubric)

def redraw():
    global number
    number += 1
    build()
    show_draft()

def edit_draft(wish):
    if not draft:
        say("Сейчас нет черновика. Сначала выбери новость.")
        return
    if not wish:
        say("Напиши так: правка: сделай короче")
        return
    say("Переделываю, подожди.")
    task = [RULES]
    if draft["rubric"]:
        task.append(RUBRICS[draft["rubric"]][1])
    task += extra
    task.append("Переделай черновик по пожеланию автора. Факты бери только из "
                "исходного текста. Ответь только новым текстом.")
    body = ask_model("\n".join(task), "Исходный текст:\n%s\n\nЧерновик:\n%s"
                     "\n\nПожелание: %s" % (draft["source"], draft["body"], wish))
    draft["prev"].append(draft["body"])
    draft["body"] = body
    redraw()

def on_message(text):
    if command(text):
        return
    low = text.lower()
    pick = re.fullmatch(r"(разбор|спокойно)(?:\s+(\d+|https?://\S+))?", low)
    if text.isdigit() and 1 <= int(text) <= len(news):
        from_news(int(text))
    elif re.fullmatch(r"https?://\S+", text, re.I):
        from_link(text)
    elif pick:
        rubric, what = pick.group(1), pick.group(2)
        if not what:
            say("Напиши номер новости или ссылку: %s 2" % rubric)
        elif what.isdigit():
            from_news(int(what), rubric)
        else:
            from_link(text.split()[1], rubric)
    elif low.startswith("правка"):
        edit_draft(text[6:].strip(" :"))
    elif low == "верни":
        if draft and draft["prev"]:
            draft["body"] = draft["prev"].pop()
            redraw()
        else:
            say("Возвращать нечего.")
    elif draft and text and not text.startswith("/") and not text.isdigit():
        verdict = re.match(r"вывод\s*:", low)
        rating = re.match(r"оценка\s*:", low)
        if draft["rubric"] and verdict:
            draft["verdict"] = text[verdict.end():].strip()
        elif draft["rubric"] and rating:
            draft["opinion"] = text[rating.end():].strip()
        else:
            draft["opinion"] = text
        redraw()
    else:
        say(HELP)

def build():
    text = draft["body"]
    mine, end = draft["opinion"], draft["verdict"]
    if draft["rubric"]:
        text = RUBRICS[draft["rubric"]][0] + "\n\n" + text
        if mine or end:
            text += "\n\nМнение автора."
            if mine:
                text += "\nОценка: " + mine
            if end:
                text += "\nВывод: " + end
    elif mine:
        text += "\n\nМнение автора: " + mine
    draft["text"] = (text + "\n\nИсточник: " + source_name(draft["link"])
                     + "\n" + draft["link"])

def on_button(data):
    global draft
    action, n = data.split(":")
    if not draft or int(n) != number:
        say("Это старый черновик.")
        return
    if action == "pub":
        tg("sendMessage", chat_id=CHAT_ID, text=draft["text"][:4000])
        history.append(draft["title"])
        add_log(draft["title"], "now")
        save_settings()
        say("Опубликовано.")
    elif action == "plan":
        slot = next_slot(True)
        queue.append({"at": slot.isoformat(), "text": draft["text"],
                      "title": draft["title"]})
        queue.sort(key=lambda x: x["at"])
        history.append(draft["title"])
        save_settings()
        say("Поставил в расписание: " + when(slot))
    else:
        say("Отменено.")
    draft = None

def handle(update):
    button = update.get("callback_query")
    message = button["message"] if button else update.get("message")
    if not message or message["chat"]["type"] != "private":
        return
    user = (button or message)["from"]["id"]
    if OWNER_ID == 0:
        tg("sendMessage", chat_id=user, text="Твой номер: %d" % user)
        return
    if user != OWNER_ID:
        return
    if button:
        try:
            tg("answerCallbackQuery", callback_query_id=button["id"])
        except Exception as e:
            print("Отметка кнопки:", e, flush=True)
        on_button(button["data"])
    else:
        on_message(message.get("text", "").strip())

def main():
    if not TOKEN or not API_KEY:
        raise SystemExit("Нет BOT_TOKEN или API_KEY в настройках Bothost")
    load_settings()
    offset, fails, told, started = 0, 0, False, False
    while True:
        if OWNER_ID:
            try:
                publish_due()
            except Exception as e:
                print("Расписание:", e, flush=True)
            try:
                digest_due()
            except Exception as e:
                print("Сводка:", e, flush=True)
        try:
            if not started:
                old = tg("getUpdates", offset=-1)
                offset = old[-1]["update_id"] + 1 if old else 0
                started = True
                print("Бот работает. Пиши ему в Телеграме.", flush=True)
            updates = tg("getUpdates", offset=offset, timeout=30,
                         allowed_updates='["message","callback_query"]')
            fails, told = 0, False
        except Exception as e:
            # одиночные сетевые обрывы переживаем молча
            fails += 1
            print("Ошибка связи:", e, flush=True)
            if OWNER_ID and fails >= 5 and not told:
                try:
                    say("Нет связи с Телеграмом несколько раз подряд: %s" % e)
                    told = True
                except Exception:
                    pass
            time.sleep(min(5 * fails, 60))
            continue
        for update in updates:
            offset = update["update_id"] + 1
            try:
                handle(update)
            except Exception as e:
                # ошибка при твоей команде: сообщаем сразу
                print("Ошибка:", e, flush=True)
                try:
                    say("Не получилось: %s" % e)
                except Exception:
                    pass

main()
