SERVICES = {
    "S-001": "Лидогенерация B2B",
    "S-002": "Telegram-бот / AI-бот",
    "S-003": "Автоматизация заявок и CRM",
    "S-004": "Воронка продаж",
    "S-005": "Скрипты продаж и КП",
    "S-006": "Монтаж коротких видео",
    "S-007": "Копирайтинг и контент-план",
    "S-008": "Отчётность и дашборды",
    "S-101": "SEO-аудит",
    "S-103": "Таргет / контекстная реклама",
    "S-104": "Логотип и фирменный стиль",
    "S-106": "Веб-дизайн / UI-UX",
    "S-109": "Ведение соцсетей",
    "S-201": "Лендинг / сайт",
    "S-OTH": "Другое",
}


def service_rows(prefix, per_row=2):
    items = list(SERVICES.items())
    return [[(n, f"{prefix}:{c}") for c, n in items[i:i + per_row]] for i in range(0, len(items), per_row)]

SERVICES_EN = {
    "S-001": "B2B lead generation",
    "S-002": "Telegram bot / AI chatbot",
    "S-003": "Lead & CRM automation",
    "S-004": "Sales funnel",
    "S-005": "Sales scripts & proposals",
    "S-006": "Short video editing",
    "S-007": "Copywriting & content plan",
    "S-008": "Reporting & dashboards",
    "S-101": "SEO audit",
    "S-103": "Paid ads (social / search)",
    "S-104": "Logo & brand identity",
    "S-106": "Web design / UI-UX",
    "S-109": "Social media management",
    "S-201": "Landing page / website",
    "S-OTH": "Other",
}


def sname(code, lang="ru"):
    return (SERVICES_EN if lang == "en" else SERVICES).get(code, code)


def service_rows_l(prefix, lang="ru", per_row=2):
    items = list((SERVICES_EN if lang == "en" else SERVICES).items())
    return [[(n, f"{prefix}:{c}") for c, n in items[i:i + per_row]] for i in range(0, len(items), per_row)]
